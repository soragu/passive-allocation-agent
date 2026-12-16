"""执行落差台账：建议 vs 实际执行、月度汇总、CSV 导出。

用法：
    python src/ledger.py pending
    python src/ledger.py record --run-id 2026-12-16-rebalance --symbol 510300 --action buy --price 4.10
    python src/ledger.py monthly --month 2026-12
    python src/ledger.py export --out runs/execution_log.csv [--month 2026-12]
"""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

ROOT = SRC.parent


def _action(a: str) -> str:
    return "买入" if a == "buy" else "卖出"


def _money(x: float) -> str:
    return f"{x:,.2f}"


def exec_rate(rows) -> float | None:
    if not rows:
        return None
    return sum(1 for r in rows if r["executed"]) / len(rows)


def unexecuted(rows) -> list:
    return [r for r in rows if not r["executed"]]


def slippage_cost(row) -> float | None:
    """滑点成本（元，正=成本）。买入：多付；卖出：少收。"""
    if not row["executed"] or row.get("slippage") is None:
        return None
    sign = 1.0 if row["action"] == "buy" else -1.0
    return sign * row["slippage"] * row["suggest_shares"]


def summarize(rows) -> dict:
    total = len(rows)
    done = sum(1 for r in rows if r["executed"])
    costs = [c for c in (slippage_cost(r) for r in rows) if c is not None]
    return dict(total=total, executed=done, rate=exec_rate(rows),
                unexecuted=total - done,
                total_cost=sum(costs) if costs else None)


def monthly_markdown(month: str, rows) -> str:
    s = summarize(rows)
    out = [f"# 月度执行落差报告 · {month}", ""]
    if s["total"] == 0:
        out.append("本月无建议记录。")
        return "\n".join(out) + "\n"
    out.append(f"- 建议条数：{s['total']}")
    out.append(f"- 已执行：{s['executed']}")
    out.append(f"- 执行率：{s['rate'] * 100:.2f}%")
    out.append(f"- 未执行：{s['unexecuted']}")
    if s["total_cost"] is not None:
        out.append(f"- 滑点成本合计（元，正=成本）：{_money(s['total_cost'])}")
    out.append("")

    out.append("## 未执行清单")
    out.append("")
    un = unexecuted(rows)
    if un:
        out.append("| 日期 | run_id | 标的 | 动作 | 建议份额 | 建议金额 |")
        out.append("|---|---|---|---|---:|---:|")
        for r in un:
            out.append(f"| {r['data_date']} | {r['run_id']} | {r['symbol']} | "
                       f"{_action(r['action'])} | {r['suggest_shares']:,.0f} | "
                       f"{_money(r['suggest_value'])} |")
    else:
        out.append("无")
    out.append("")

    done_rows = [r for r in rows if r["executed"]]
    if done_rows:
        out.append("## 执行明细")
        out.append("")
        out.append("| 日期 | 标的 | 动作 | 建议价 | 成交价 | 滑点/份 | 份额 | 滑点成本 |")
        out.append("|---|---|---|---:|---:|---:|---:|---:|")
        for r in done_rows:
            cost = slippage_cost(r)
            cost_txt = _money(cost) if cost is not None else "-"
            out.append(f"| {r['data_date']} | {r['symbol']} | "
                       f"{_action(r['action'])} | {r['suggest_price']:.4f} | "
                       f"{r['exec_price']:.4f} | {r['slippage']:+.4f} | "
                       f"{r['suggest_shares']:,.0f} | {cost_txt} |")
        out.append("")

    out.append("> 滑点 = 成交价 − 建议价；滑点成本：买入为 (成交−建议)×份额，"
               "卖出为 (建议−成交)×份额，正数表示成本。")
    out.append("")
    return "\n".join(out)


def export_csv(rows, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["run_id", "data_date", "symbol", "action", "suggest_price",
              "suggest_shares", "suggest_value", "executed", "exec_price",
              "exec_date", "slippage", "slippage_cost"]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({
                "run_id": r["run_id"], "data_date": r["data_date"],
                "symbol": r["symbol"], "action": r["action"],
                "suggest_price": r["suggest_price"],
                "suggest_shares": r["suggest_shares"],
                "suggest_value": r["suggest_value"],
                "executed": "Y" if r["executed"] else "N",
                "exec_price": r["exec_price"], "exec_date": r["exec_date"],
                "slippage": r["slippage"], "slippage_cost": slippage_cost(r),
            })
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="执行落差台账")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pending = sub.add_parser("pending", help="列出未执行的建议")
    p_pending.add_argument("--month")

    p_rec = sub.add_parser("record", help="记录某条建议已执行")
    p_rec.add_argument("--run-id", required=True)
    p_rec.add_argument("--symbol", required=True)
    p_rec.add_argument("--action", required=True, choices=["buy", "sell"])
    p_rec.add_argument("--price", required=True, type=float)
    p_rec.add_argument("--date", default=None)

    p_mon = sub.add_parser("monthly", help="生成月度执行落差报告")
    p_mon.add_argument("--month", required=True)
    p_mon.add_argument("--out", default=None)

    p_exp = sub.add_parser("export", help="导出台账 CSV")
    p_exp.add_argument("--out", required=True)
    p_exp.add_argument("--month", default=None)

    args = ap.parse_args(argv)

    from db import Repo, connect
    conn = connect()
    try:
        repo = Repo(conn)
        repo.ensure_schema()
        if args.cmd == "pending":
            rows = [r for r in repo.list_execution(args.month) if not r["executed"]]
            if not rows:
                print("没有未执行的建议")
            for r in rows:
                print(f"{r['data_date']}  {r['run_id']}  {r['symbol']}  "
                      f"{r['action']}  {r['suggest_shares']:,.0f} 份  "
                      f"建议价 {r['suggest_price']:.4f}  金额 {r['suggest_value']:,.2f}")
            return 0
        if args.cmd == "record":
            ed = date.fromisoformat(args.date) if args.date else None
            ok = repo.record_execution(args.run_id, args.symbol, args.action,
                                       args.price, ed)
            if not ok:
                print("ERROR: 没有找到对应的建议记录", file=sys.stderr)
                return 1
            print(f"recorded: {args.run_id} {args.symbol} {args.action} @ {args.price}")
            return 0
        if args.cmd == "monthly":
            rows = repo.list_execution(args.month)
            text = monthly_markdown(args.month, rows)
            out = Path(args.out or ROOT / "runs" / f"monthly-{args.month}.md")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            s = summarize(rows)
            rate = f"{s['rate'] * 100:.2f}%" if s["rate"] is not None else "-"
            print(f"monthly: {out}")
            print(f"suggestions: {s['total']}  executed: {s['executed']}  rate: {rate}")
            return 0
        if args.cmd == "export":
            rows = repo.list_execution(args.month)
            out = Path(args.out)
            n = export_csv(rows, out)
            print(f"exported: {out} ({n} rows)")
            return 0
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
