"""被动策略回测：定投 vs 一次性、再平衡 vs 不调、红利 vs 宽基。

数据：东财 push2his（历史K线，前复权=含分红再投资），2015 起。
口径说明：DCA/再平衡都有持续投入，用「期末市值 / 总投入 − 1」作总收益，
最大回撤用账户市值路径（用户实际感受到的），不做被投入污染的 CAGR。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).parent
CACHE = ROOT / "cache" / "em_kline"
CACHE.mkdir(parents=True, exist_ok=True)
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

H = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
KURL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"

ETFS = {
    "510300": ("1.510300", "沪深300"),
    "510500": ("1.510500", "中证500"),
    "510880": ("1.510880", "中证红利"),
    "511010": ("1.511010", "国债ETF"),
    "513500": ("1.513500", "标普500"),
    "159915": ("0.159915", "创业板"),
}


def em_kline(secid: str) -> pd.DataFrame:
    f = CACHE / f"{secid}.parquet"
    if f.exists():
        return pd.read_parquet(f)
    r = requests.get(KURL, params=dict(
        secid=secid, fields1="f1,f2,f3,f4,f5,f6",
        fields2="f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        klt=101, fqt=1, beg="20150101", end="20500101"), headers=H, timeout=20).json()
    df = pd.DataFrame([ln.split(",") for ln in r["data"]["klines"]],
                      columns=["date", "open", "close", "high", "low", "volume",
                               "amount", "amplitude", "pct", "change", "turnover"])
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["date"] = pd.to_datetime(df["date"])
    df.to_parquet(f, index=False)
    time.sleep(0.3)
    return df


def _value_stats(value: pd.Series, total_invested: float) -> dict:
    """账户市值路径：总收益、最大回撤、月度波动。"""
    v = value.dropna()
    total_ret = v.iloc[-1] / total_invested - 1
    dd = (v / v.cummax() - 1).min()
    mret = v.pct_change().dropna()
    vol = mret.std() * np.sqrt(12)
    return dict(final=round(float(v.iloc[-1]), 0),
                total_return=round(float(total_ret), 4),
                max_dd=round(float(dd), 4),
                vol_monthly=round(float(vol), 4))


def monthly_first_close(df: pd.DataFrame) -> pd.Series:
    return df.set_index("date")["close"].resample("MS").first().dropna()


# ---------------- E1：定投 vs 一次性（沪深300） ----------------
def bt1(df: pd.DataFrame, monthly: float = 10000.0):
    mc = monthly_first_close(df)
    n = len(mc)
    total = monthly * n
    lump_final = total * mc.iloc[-1] / mc.iloc[0]
    shares = float((monthly / mc).sum())
    dca_final = shares * mc.iloc[-1]
    price_dd = float((mc / mc.cummax() - 1).min())
    return dict(
        months=n, total_invested=round(total, 0),
        lump_final=round(lump_final, 0), dca_final=round(dca_final, 0),
        lump_total_ret=round(float(mc.iloc[-1] / mc.iloc[0] - 1), 4),
        dca_total_ret=round(float(dca_final / total - 1), 4),
        dca_avg_cost=round(float(total / shares), 4),
        avg_price=round(float(mc.mean()), 4),
        price_max_dd=price_dd,
    )


# ---------------- E2：再平衡 vs 不调（60/40） ----------------
def bt2(df_a: pd.DataFrame, df_b: pd.DataFrame, monthly: float = 10000.0,
        wa: float = 0.6, annual: bool = True, threshold: float | None = None):
    ca = monthly_first_close(df_a)
    cb = monthly_first_close(df_b)
    common = ca.index.intersection(cb.index)
    ca, cb = ca.loc[common], cb.loc[common]
    total = monthly * len(common)

    def run(rebalance: bool):
        sha = shb = 0.0
        curve = []
        for i, dt in enumerate(common):
            sha += monthly * wa / ca.iloc[i]
            shb += monthly * (1 - wa) / cb.iloc[i]
            if rebalance:
                val_a, val_b = sha * ca.iloc[i], shb * cb.iloc[i]
                tot = val_a + val_b
                drift = abs(val_a / tot - wa) if tot else 0.0
                if (annual and dt.month == 1) or (threshold is not None and drift > threshold):
                    sha, shb = tot * wa / ca.iloc[i], tot * (1 - wa) / cb.iloc[i]
            curve.append(sha * ca.iloc[i] + shb * cb.iloc[i])
        return pd.Series(curve, index=common)

    return dict(
        months=len(common), total_invested=round(total, 0),
        annual_rebalance=_value_stats(run(True), total),
        no_rebalance=_value_stats(run(False), total),
    )


def bt3_buy_hold(dfs: dict) -> dict:
    out = {}
    for code, df in dfs.items():
        d = df.set_index("date")
        equity = d["close"] / d["close"].iloc[0]
        yrs = (equity.index[-1] - equity.index[0]).days / 365.25
        cagr = equity.iloc[-1] ** (1 / yrs) - 1
        out[code] = dict(cagr=round(float(cagr), 4),
                         max_dd=round(float((equity / equity.cummax() - 1).min()), 4))
    return out


def main():
    data = {}
    for code, (secid, name) in ETFS.items():
        try:
            data[code] = em_kline(secid)
            print(f"{code} {name}: {len(data[code])} bars")
        except Exception as e:  # noqa: BLE001
            print(f"{code} FAIL: {e}")

    res = {}
    res["E1_dca_vs_lump_510300"] = bt1(data["510300"])
    print("E1", res["E1_dca_vs_lump_510300"])

    res["E2_rebalance_annual"] = bt2(data["510300"], data["511010"], annual=True)
    print("E2 annual", res["E2_rebalance_annual"]["annual_rebalance"],
          res["E2_rebalance_annual"]["no_rebalance"])

    res["E2_rebalance_threshold5"] = bt2(data["510300"], data["511010"],
                                         annual=False, threshold=0.05)["annual_rebalance"]
    print("E2 threshold5", res["E2_rebalance_threshold5"])

    res["E3_buy_hold"] = bt3_buy_hold({k: data[k] for k in ("510300", "510500", "510880", "513500")})
    print("E3", {k: (v["cagr"], v["max_dd"]) for k, v in res["E3_buy_hold"].items()})

    (OUT / "results4.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", OUT / "results4.json")


if __name__ == "__main__":
    main()
