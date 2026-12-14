"""实验：执行假设 / 随机准入 / 止损参数 / purge gap / 参数规模。

输出 research/out/results.json 与 results.md。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from engine import Params, backtest, prepare_arrays, summarize, _ok
import fetch
from prepare import START, END

ROOT = Path(__file__).parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)


def load():
    panel = pd.read_parquet(ROOT / "cache" / "panel.parquet")
    prep = prepare_arrays(panel)
    atr_map = panel.set_index(["date", "symbol"])["atr"].to_dict()
    prep["atr_map"] = atr_map
    idx = fetch.fetch_index()
    idx = idx[(idx["date"] >= pd.Timestamp("2025-01-01"))].reset_index(drop=True)
    idx["ret20"] = idx["close"].pct_change(20)
    idx_ret20 = dict(zip(idx["date"], idx["ret20"]))

    cal = list(idx["date"])
    lo = pd.Timestamp(START)
    hi = pd.Timestamp(END)
    dates = [d for d in cal if lo <= d <= hi]
    reb = dates[::5]                      # 每周一次
    if reb[-1] != dates[-1]:
        reb.append(dates[-1])
    return prep, idx, idx_ret20, reb


def eligible_map(prep, p: Params, only_dates=None) -> dict:
    by_date = prep["by_date"]
    arrays = prep["arrays"]
    out = {}
    for t, cs in by_date.items():
        if only_dates is not None and t not in only_dates:
            continue
        lst = []
        for row in cs.itertuples(index=False):
            arr = arrays.get(row.symbol)
            if arr is None:
                continue
            di = int(np.searchsorted(arr["dates"], np.datetime64(t), side="left"))
            if di >= len(arr["dates"]) or arr["dates"][di] != np.datetime64(t):
                continue
            if _ok(row, p, di + 1):
                lst.append(row.symbol)
        out[t] = lst
    return out


def trade_ret(prep, sym, t, t_next, atr, p, fill="t1_open", use_stop=True, cost_bps=35.0):
    arr = prep["arrays"][sym]
    di = int(np.searchsorted(arr["dates"], np.datetime64(t), side="left"))
    if fill == "t_close":
        entry, ei = float(arr["close"][di]), di
    else:
        ei = di + 1
        if ei >= len(arr["dates"]):
            return None, False
        entry = float(arr["open"][ei]) if fill == "t1_open" else float(
            (arr["high"][ei] + arr["low"][ei] + arr["close"][ei]) / 3)
    xi = int(np.searchsorted(arr["dates"], np.datetime64(t_next), side="left"))
    xi = min(xi, len(arr["dates"]) - 1)
    exit_px, stopped = float(arr["open"][xi]), False
    stop = entry - p.atr_mult * atr if use_stop and p.atr_mult > 0 else None
    if stop is not None:
        for j in range(ei, xi + 1):
            lo, op = arr["low"][j], arr["open"][j]
            if lo <= stop:
                exit_px, stopped = (op if op < stop else stop), True
                break
    return exit_px / entry - 1 - cost_bps / 1e4, stopped


def main():
    prep, idx, idx_ret20, reb = load()
    print(f"rebalance dates: {len(reb)}  {reb[0].date()} -> {reb[-1].date()}")
    res = {"meta": dict(
        start=str(reb[0].date()), end=str(reb[-1].date()), periods=len(reb) - 1,
        codes=len(prep["arrays"]),
        universe="主板+创业板, 剔除ST, 价格>=2, 流通市值>=40亿, 当日成交额>=0.8亿, 取成交额前1200",
        cost_bps=35,
        caveat="股票池为当前存活名单（无历史成分/退市股），存在幸存者偏差",
    )}

    p = Params()

    # ---- 基准：沪深300 同期
    bench = idx[(idx["date"] >= reb[0]) & (idx["date"] <= reb[-1])]
    res["benchmark_hs300"] = float(round(bench["close"].iloc[-1] / bench["close"].iloc[0] - 1, 4))

    # ---- 策略基线
    tr = backtest(prep, reb, idx_ret20, p)
    res["baseline"] = summarize(tr)
    print("baseline", res["baseline"])

    # ---- E2 执行假设
    e2 = {}
    for fill in ["t_close", "t1_open", "t1_vwap"]:
        s = summarize(backtest(prep, reb, idx_ret20, p, fill=fill))
        e2[fill] = s
        print("E2", fill, s["mean"], s["total"])
    res["E2_fill_assumption"] = e2

    # ---- E7 止损参数
    e7 = {}
    for m in [1.5, 2.0, 2.5, 0.0]:
        s = summarize(backtest(prep, reb, idx_ret20, Params(atr_mult=m), use_stop=(m > 0)))
        e7[str(m)] = s
        print("E7 atr", m, s["mean"], s["win"], s["payoff"])
    res["E7_stop_atr"] = e7

    # ---- E5 随机准入
    em = eligible_map(prep, p, only_dates=set(reb))
    atr_map = prep["atr_map"]
    rng = np.random.default_rng(42)
    strat_pw = tr.groupby("date")["ret"].mean()
    sims, wins = [], 0
    for _ in range(200):
        rows = []
        for k, t in enumerate(reb[:-1]):
            cand = em.get(t, [])
            if len(cand) < p.topn:
                continue
            pick = rng.choice(len(cand), size=p.topn, replace=False)
            rets = []
            for i in pick:
                sym = cand[i]
                atr = atr_map.get((t, sym))
                if atr is None or np.isnan(atr):
                    continue
                r, _ = trade_ret(prep, sym, t, reb[k + 1], float(atr), p)
                if r is not None:
                    rets.append(r)
            if rets:
                rows.append(np.mean(rets))
        sims.append(float(np.mean(rows)) if rows else np.nan)
    sims = np.array(sims)
    strat_mean = float(strat_pw.mean())
    wins = int((sims >= strat_mean).sum())
    res["E5_random_admission"] = dict(
        strategy_weekly_mean=round(strat_mean, 5),
        random_mean=round(float(np.nanmean(sims)), 5),
        random_p5=round(float(np.nanpercentile(sims, 5)), 5),
        random_p95=round(float(np.nanpercentile(sims, 95)), 5),
        random_n=200,
        pct_of_random_below_strategy=round(1 - wins / len(sims), 4),
    )
    print("E5", res["E5_random_admission"])

    # ---- E3 purge gap：滚动选 atr_mult，gap 变化
    e3 = {}
    grid = [1.5, 2.0, 2.5]
    block = 4
    for gap_days in [0, 5, 10, 20]:
        oos = []
        for s0 in range(20, len(reb) - block, block):
            test = reb[s0:s0 + block]
            # 交易日 gap 按 1.5 个自然日/交易日近似
            cut = pd.Timestamp(test[0]) - pd.Timedelta(days=round(gap_days * 1.5))
            train = [d for d in reb[:s0] if d <= cut][-24:]
            if len(train) < 6:
                continue
            best, best_m = None, 2.0
            for m in grid:
                mm = summarize(backtest(prep, train, idx_ret20, Params(atr_mult=m), use_stop=True))["mean"]
                if mm is not None and (best is None or mm > best):
                    best, best_m = mm, m
            s = summarize(backtest(prep, test, idx_ret20, Params(atr_mult=best_m), use_stop=True))
            if s["mean"] is not None:
                oos.append(s)
        if oos:
            e3[str(gap_days)] = dict(
                folds=len(oos),
                mean=round(float(np.mean([o["mean"] for o in oos])), 5),
                win=round(float(np.mean([o["win"] for o in oos])), 4),
            )
    res["E3_purge_gap"] = e3
    print("E3", e3)

    # ---- E4 参数规模 vs 样本内外差距
    split = int(len(reb) * 0.6)
    is_dates, oos_dates = reb[:split], reb[split:]
    configs = {
        1: dict(atr_mult=[1.5, 2.0, 2.5]),
        2: dict(atr_mult=[1.5, 2.0, 2.5], topn=[5, 7]),
        3: dict(atr_mult=[1.5, 2.0, 2.5], topn=[5, 7], min_amt20=[1.0e8, 1.5e8, 3.0e8]),
        4: dict(atr_mult=[1.5, 2.0, 2.5], topn=[5, 7], min_amt20=[1.0e8, 1.5e8, 3.0e8],
                w_mom=[0.5, 1.0, 1.5]),
    }
    e4 = {}
    for k, gridcfg in configs.items():
        keys = list(gridcfg)
        best = None
        import itertools
        for combo in itertools.product(*[gridcfg[x] for x in keys]):
            kw = dict(zip(keys, combo))
            s = summarize(backtest(prep, is_dates, idx_ret20, Params(**kw)))
            if s["mean"] is not None and (best is None or s["mean"] > best[0]):
                best = (s["mean"], kw, s)
        if best is None:
            continue
        oos = summarize(backtest(prep, oos_dates, idx_ret20, Params(**best[1])))
        e4[str(k)] = dict(best_params=best[1], is_mean=best[0], oos_mean=oos["mean"],
                          gap=round(best[0] - oos["mean"], 5) if oos["mean"] is not None else None,
                          trials=len(list(itertools.product(*[gridcfg[x] for x in keys]))))
    res["E4_param_count"] = e4
    print("E4", {k: (v["is_mean"], v["oos_mean"]) for k, v in e4.items()})

    (OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", OUT / "results.json")


if __name__ == "__main__":
    main()
