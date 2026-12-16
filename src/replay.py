"""replay <run_id>：用 RUN_SNAPSHOT 重放当期，报告逐字节一致。

用法：
    python src/replay.py 2026-12-16-rebalance
    python src/replay.py 2026-12-16-rebalance --check    # 只比对，不写文件
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from db import Repo, connect  # noqa: E402
from portfolio import plan  # noqa: E402
from portfolio.models import Policy, Portfolio  # noqa: E402
from report import render_report  # noqa: E402
from run import build_target  # noqa: E402

ROOT = SRC.parent


def replay_from_snapshot(snap: dict) -> str:
    cash = float(snap["cash"])
    rows = snap["target"]
    holdings = {str(k): float(v) for k, v in snap["holdings"].items()}
    prices = {str(k): float(v) for k, v in snap["prices"].items()}
    policy = Policy(**snap["policy"])
    target, instruments = build_target(rows)
    portfolio = Portfolio(cash=cash, holdings=holdings)
    result = plan(portfolio, target, prices, instruments, policy)
    total = cash + sum(holdings.get(sym, 0.0) * prices[sym] for sym in prices)
    cw = snap.get("class_weights")
    return render_report(result, instruments, total, snap["data_date"],
                         dca_items=snap.get("dca_items"),
                         class_weights=tuple(cw) if cw else None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="按 run 快照重放报告")
    ap.add_argument("run_id")
    ap.add_argument("--out", default=None)
    ap.add_argument("--check", action="store_true", help="只比对哈希，不写文件")
    args = ap.parse_args(argv)

    conn = connect()
    try:
        repo = Repo(conn)
        raw = repo.load_snapshot(args.run_id)
        if not raw:
            print(f"ERROR: 没有 {args.run_id} 的快照（只看启用快照后的 run）",
                  file=sys.stderr)
            return 1
        snap = json.loads(raw)
        text = replay_from_snapshot(snap)
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        ok = (h == snap.get("report_sha256"))
        print(f"replay: {args.run_id}  hash_match={ok}")
        if not args.check:
            out = Path(args.out or ROOT / "runs" / f"replay-{args.run_id}.md")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            print(f"report: {out}")
        return 0 if ok else 3
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
