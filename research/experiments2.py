"""补充实验：打分的信息含量（IC）、成本敏感性、持有期。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from engine import Params, backtest, score_row, summarize, _ok
from experiments import load, eligible_map, trade_ret

ROOT = Path(__file__).parent
OUT = ROOT / "out"


def forward_ret(prep, sym, t, horizon=5):
    arr = prep["arrays"][sym]
    di = int(np.searchsorted(arr["dates"], np.datetime64(t), side="left"))
    if di + 1 + horizon >= len(arr["dates"]):
        return None
    return float(arr["open"][di + 1 + horizon] / arr["open"][di + 1] - 1)


def main():
    prep, idx, idx_ret20, reb = load()
    res = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
    p = Params()

    # ---------- IC：打分与未来 5 日收益的秩相关
    ics, ics10 = [], []
    for t in reb[:-1]:
        cs = prep["by_date"].get(t)
        if cs is None:
            continue
        ir = idx_ret20.get(t, 0.0)
        rows = []
        for row in cs.itertuples(index=False):
            arr = prep["arrays"].get(row.symbol)
            if arr is None:
                continue
            di = int(np.searchsorted(arr["dates"], np.datetime64(t), side="left"))
            if di >= len(arr["dates"]) or arr["dates"][di] != np.datetime64(t):
                continue
            if not _ok(row, p, di + 1):
                continue
            f5 = forward_ret(prep, row.symbol, t, 5)
            f10 = forward_ret(prep, row.symbol, t, 10)
            if f5 is None:
                continue
            rows.append((score_row(row, ir), f5, f10))
        if len(rows) < 30:
            continue
        a = np.array(rows, dtype=float)
        ics.append(stats.spearmanr(a[:, 0], a[:, 1]).statistic)
        if not np.isnan(a[:, 2]).all():
            ics10.append(stats.spearmanr(a[:, 0], a[:, 2]).statistic)

    ics = np.array(ics)
    ics10 = np.array(ics10)
    def ic_stat(x):
        return dict(
            n_periods=int(len(x)), mean_ic=round(float(np.nanmean(x)), 4),
            std=round(float(np.nanstd(x)), 4),
            ic_ir=round(float(np.nanmean(x) / np.nanstd(x)), 3) if np.nanstd(x) > 0 else None,
            t_stat=round(float(stats.ttest_1samp(x[~np.isnan(x)], 0).statistic), 2),
            positive_share=round(float((x > 0).mean()), 3),
        )
    res["IC"] = {"fwd5": ic_stat(ics), "fwd10": ic_stat(ics10)}
    print("IC", res["IC"])

    # ---------- 成本敏感性
    e8 = {}
    for c in [0, 15, 35, 60]:
        s = summarize(backtest(prep, reb, idx_ret20, p, cost_bps=c))
        e8[str(c)] = dict(per_week=s["per_week"], weekly_total=s["weekly_total"], win=s["win"])
    res["E8_cost_sensitivity"] = e8
    print("E8", e8)

    # ---------- 持有期 5 vs 10 交易日
    e9 = {}
    for step in [5, 10]:
        reb2 = reb[::step // 5] if step % 5 == 0 else reb
        if reb2[-1] != reb[-1]:
            reb2.append(reb[-1])
        s = summarize(backtest(prep, reb2, idx_ret20, p))
        e9[f"hold_{step}d"] = dict(per_week=s["per_week"], weekly_total=s["weekly_total"],
                                   win=s["win"], n=s["n"])
    res["E9_holding_period"] = e9
    print("E9", e9)

    # ---------- 零成本下的随机对照（剥离成本，只看选股能力）
    em = eligible_map(prep, p, only_dates=set(reb))
    atr_map = prep["atr_map"]
    rng = np.random.default_rng(7)
    sims = []
    for _ in range(100):
        rows = []
        for k, t in enumerate(reb[:-1]):
            cand = em.get(t, [])
            if len(cand) < p.topn:
                continue
            pick = rng.choice(len(cand), size=p.topn, replace=False)
            rr = []
            for i in pick:
                sym = cand[i]
                atr = atr_map.get((t, sym))
                if atr is None or np.isnan(atr):
                    continue
                r, _ = trade_ret(prep, sym, t, reb[k + 1], float(atr), p, cost_bps=0)
                if r is not None:
                    rr.append(r)
            if rr:
                rows.append(np.mean(rr))
        sims.append(float(np.mean(rows)))
    sims = np.array(sims)
    base0 = summarize(backtest(prep, reb, idx_ret20, p, cost_bps=0))
    res["E5b_random_zero_cost"] = dict(
        strategy_per_week=base0["per_week"],
        random_mean=round(float(sims.mean()), 5),
        random_p5=round(float(np.percentile(sims, 5)), 5),
        random_p95=round(float(np.percentile(sims, 95)), 5),
        pct_below=round(float((sims >= base0["per_week"]).mean()), 4),
    )
    print("E5b", res["E5b_random_zero_cost"])

    (OUT / "results2.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved results2.json")


if __name__ == "__main__":
    main()
