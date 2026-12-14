"""准备实验数据：选池 → 拉日线 → 算指标 → 存 panel.parquet。"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd

import fetch
from engine import add_indicators

ROOT = Path(__file__).parent
CACHE = ROOT / "cache"
PANEL = CACHE / "panel.parquet"

START = "2025-12-01"
END = "2026-12-11"
TOPN_BY_AMOUNT = 1200


def build_universe() -> list[str]:
    u = fetch.fetch_universe()
    u = u.copy()
    u["nmc_yuan"] = u["nmc"] * 1e4                      # 新浪 nmc 单位：万元
    u = u[~u["symbol"].str.startswith("bj")]            # 排除北交所
    u = u[~u["code"].astype(str).str.startswith("68")]  # 排除科创板（默认关闭）
    u = u[~u["name"].astype(str).str.contains("ST", na=False)]
    u = u[(u["trade"] >= 2.0) & (u["nmc_yuan"] >= 40e8) & (u["amount"] >= 0.8e8)]
    u = u.sort_values("amount", ascending=False).head(TOPN_BY_AMOUNT)
    print(f"universe: {len(u)} symbols (top {TOPN_BY_AMOUNT} by amount, "
          f"filter: no bj/68, no ST, price>=2, nmc>=40亿, amount>=0.8亿)")
    return u["symbol"].tolist()


def main() -> None:
    syms = build_universe()
    t0 = time.time()
    got = fetch.fetch_many(syms, workers=6)
    print(f"kline: {len(got)} in {time.time()-t0:.0f}s")

    frames = []
    for sym, df in got.items():
        if len(df) < 150:
            continue
        d = add_indicators(df)
        d["symbol"] = sym
        frames.append(d)
    panel = pd.concat(frames, ignore_index=True)
    panel = panel[["date", "symbol", "open", "close", "high", "low", "volume", "amount",
                   "ma5", "ma10", "ma20", "ma60", "slope20", "atr", "amt20",
                   "ret5", "ret20", "high20", "volma20", "volma5", "vr", "rsi",
                   "bias20", "prev_close", "pct"]]
    panel.to_parquet(PANEL, index=False)
    print("panel:", panel.shape, "codes:", panel["symbol"].nunique(),
          "dates:", panel["date"].min().date(), "->", panel["date"].max().date())


if __name__ == "__main__":
    main()
