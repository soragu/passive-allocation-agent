"""回测引擎：横截面打分 + 撮合 + 止损。"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


def add_indicators(df: pd.DataFrame, ma=(5, 10, 20, 60), atr_n: int = 14) -> pd.DataFrame:
    d = df.sort_values("date").reset_index(drop=True).copy()
    for w in ma:
        d[f"ma{w}"] = d["close"].rolling(w).mean()
    d["slope20"] = d["ma20"].pct_change(5)
    tr = pd.concat([
        d["high"] - d["low"],
        (d["high"] - d["close"].shift()).abs(),
        (d["low"] - d["close"].shift()).abs(),
    ], axis=1).max(axis=1)
    d["atr"] = tr.rolling(atr_n).mean()
    d["amt20"] = d["amount"].rolling(20).mean()
    d["ret5"] = d["close"].pct_change(5)
    d["ret20"] = d["close"].pct_change(20)
    d["high20"] = d["high"].rolling(20).max()
    d["volma20"] = d["volume"].rolling(20).mean()
    d["volma5"] = d["volume"].rolling(5).mean()
    d["vr"] = d["volume"] / d["volma20"]
    d["rsi"] = _rsi(d["close"], 14)
    d["bias20"] = d["close"] / d["ma20"] - 1
    d["prev_close"] = d["close"].shift()
    d["pct"] = d["close"].pct_change()
    return d


def _rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    up = delta.clip(lower=0).rolling(n).mean()
    dn = (-delta.clip(upper=0)).rolling(n).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


@dataclass
class Params:
    topn: int = 5
    min_amt20: float = 1.5e8
    min_price: float = 2.0
    min_listed: int = 120
    atr_mult: float = 2.0
    w_mom: float = 1.0          # 动量维度缩放（用于 E4 参数规模）
    max_per_sector: int = 99
    extra: dict = field(default_factory=dict)


def prepare_arrays(panel: pd.DataFrame) -> dict:
    """把长表拆成：按日横截面 + 每个标的的价格数组。"""
    panel = panel.sort_values(["date", "symbol"]).reset_index(drop=True)
    by_date = {t: g for t, g in panel.groupby("date", sort=True)}
    arrays = {}
    for sym, g in panel.groupby("symbol", sort=False):
        g = g.sort_values("date")
        arrays[sym] = dict(
            dates=g["date"].values,
            open=g["open"].to_numpy(float),
            low=g["low"].to_numpy(float),
            high=g["high"].to_numpy(float),
            close=g["close"].to_numpy(float),
        )
    return dict(by_date=by_date, arrays=arrays)


def score_row(r, idx_ret20: float, w_mom: float = 1.0) -> float:
    s = 0.0
    if r.close > r.ma20:
        s += 6
    if r.close > r.ma60:
        s += 6
    if r.ma5 > r.ma10 > r.ma20 > r.ma60:
        s += 6
    if r.ma20 > r.ma60:
        s += 6
    if r.slope20 >= 0.02:
        s += 6
    elif r.slope20 > 0:
        s += 3
    rs20 = r.ret20 - idx_ret20
    mom = 10 if rs20 >= 0.15 else 7 if rs20 >= 0.05 else 4 if rs20 >= 0 else 0
    r20 = r.ret20
    mom += 10 if 0.05 <= r20 <= 0.15 else 8 if 0.15 < r20 <= 0.30 else 5 if 0.30 < r20 <= 0.50 else 2 if r20 > 0.50 else 0
    mom += 5 if r.close >= r.high20 else 0
    s += w_mom * mom
    vr = r.vr
    s += 8 if 1.2 <= vr <= 2.5 else 5 if 2.5 < vr <= 4 else 2 if vr > 4 or vr < 0.8 else 0
    s += 8 if (r.close > r.high20 and vr >= 1.5) else 4 if r.close > r.high20 else 0
    s += 5 if (abs(r.close / r.ma20 - 1) <= 0.03 and r.volume <= 0.7 * r.volma5) else 0
    s += 4 if (r.volma5 / r.volma20) >= 1.2 else 2 if (r.volma5 / r.volma20) >= 1.0 else 0
    return s


def _ok(row, p: Params, listed: int) -> bool:
    return (listed >= p.min_listed and row.close >= p.min_price
            and not np.isnan(row.amt20) and row.amt20 >= p.min_amt20
            and not np.isnan(row.ma60) and not np.isnan(row.atr) and row.atr > 0)


def backtest(prep: dict, reb_dates, idx_ret20: dict, p: Params,
             fill: str = "t1_open", use_stop: bool = True,
             cost_bps: float = 35.0, random_pick: bool = False,
             rng: np.random.Generator | None = None) -> pd.DataFrame:
    by_date, arrays = prep["by_date"], prep["arrays"]
    trades = []
    for k, t in enumerate(reb_dates[:-1]):
        cs = by_date.get(t)
        if cs is None:
            continue
        t_next = reb_dates[k + 1]
        ir20 = idx_ret20.get(t, 0.0)
        rows = []
        for row in cs.itertuples(index=False):
            arr = arrays.get(row.symbol)
            if arr is None:
                continue
            di = int(np.searchsorted(arr["dates"], np.datetime64(t), side="left"))
            if di >= len(arr["dates"]) or arr["dates"][di] != np.datetime64(t):
                continue
            if not _ok(row, p, di + 1):
                continue
            rows.append((row.symbol, row, score_row(row, ir20, p.w_mom)))
        if len(rows) < p.topn:
            continue
        rows.sort(key=lambda x: x[2], reverse=True)
        if random_pick and rng is not None:
            picks = [rows[i] for i in rng.choice(len(rows), size=p.topn, replace=False)]
        else:
            picks = rows[: p.topn]

        for sym, row, sc in picks:
            arr = arrays[sym]
            di = int(np.searchsorted(arr["dates"], np.datetime64(t), side="left"))
            if fill == "t_close":
                entry, ei = float(arr["close"][di]), di
            else:
                ei = di + 1
                if ei >= len(arr["dates"]):
                    continue
                if fill == "t1_open":
                    entry = float(arr["open"][ei])
                else:
                    entry = float((arr["high"][ei] + arr["low"][ei] + arr["close"][ei]) / 3)
            stop = entry - p.atr_mult * float(row.atr) if use_stop and p.atr_mult > 0 else None
            xi = int(np.searchsorted(arr["dates"], np.datetime64(t_next), side="left"))
            xi = min(xi, len(arr["dates"]) - 1)
            exit_px, stopped = float(arr["open"][xi]), False
            if stop is not None:
                for j in range(ei, xi + 1):
                    lo, op = arr["low"][j], arr["open"][j]
                    if lo <= stop:
                        exit_px, stopped = (op if op < stop else stop), True
                        break
            ret = exit_px / entry - 1 - cost_bps / 1e4
            trades.append(dict(date=t, symbol=sym, score=sc, entry=entry, exit=exit_px,
                               ret=ret, stopped=stopped,
                               stop_pct=(1 - stop / entry) if stop else np.nan))
    return pd.DataFrame(trades)


def summarize(tr: pd.DataFrame) -> dict:
    if tr is None or tr.empty:
        return dict(n=0, mean=None, win=None, payoff=None, total=None, stopped_share=None)
    r = tr["ret"]
    wins = r > 0
    wk = r.groupby(tr["date"]).mean()
    return dict(
        n=len(tr),
        mean=float(round(r.mean(), 5)),
        median=float(round(r.median(), 5)),
        win=float(round(wins.mean(), 4)),
        avg_win=float(round(r[wins].mean(), 5)) if wins.any() else None,
        avg_loss=float(round(r[~wins].mean(), 5)) if (~wins).any() else None,
        payoff=float(round(abs(r[wins].mean() / r[~wins].mean()), 2)) if wins.any() and (~wins).any() else None,
        std=float(round(r.std(), 5)),
        per_week=float(round(wk.mean(), 5)),
        weekly_total=float(round((1 + wk).prod() - 1, 4)),
        weeks=int(len(wk)),
        stopped_share=float(round(tr["stopped"].mean(), 4)),
    )
