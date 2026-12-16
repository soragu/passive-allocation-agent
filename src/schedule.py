"""调度：非交易日静默退出；交易日按节律执行（月度检查/补跑、定投到期、半年兜底）。

用法：
    python src/schedule.py
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from datasource import EastmoneyPriceSource  # noqa: E402
from db import Repo, connect  # noqa: E402
from portfolio.dca import is_due  # noqa: E402
from portfolio.models import Policy  # noqa: E402

ROOT = SRC.parent
MARKET_INDEX = "000300"


def decide(today: date, index_dates: set[str], dca_due: bool,
           month_has_run: bool) -> tuple[bool, bool, str]:
    """返回 (是否运行, 是否强制再平衡, 原因)。纯函数。"""
    if today.weekday() >= 5:
        return False, False, "weekend"
    if today.isoformat() not in index_dates:
        return False, False, "non_trading_day"
    if not month_has_run:
        if today.month in (1, 7):
            return True, True, "half_year_fallback"
        return True, False, "monthly_check"
    if dca_due:
        return True, False, "dca_due"
    return False, False, "nothing_due"


def _record_skipped(repo, today: date, pv: str) -> None:
    if repo is None:
        return
    try:
        repo.save_run(f"{today.isoformat()}-skipped", today.isoformat(),
                      "skipped", None, pv)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: 写 skipped RUN 失败: {type(e).__name__}: {e}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="调度器：非交易日静默，交易日按节律运行")
    ap.add_argument("--config", default=str(ROOT / "config" / "settings.yaml"))
    ap.add_argument("--today", default=None, help="覆盖今天（YYYY-MM-DD，测试用）")
    args = ap.parse_args(argv)

    from run import load_config, policy_version  # noqa: E402
    from run import main as run_main  # noqa: E402

    cfg = load_config(Path(args.config))
    policy = Policy(**{k: v for k, v in (cfg.get("policy") or {}).items()
                       if k in Policy.__dataclass_fields__})
    pv = policy_version(policy)
    today = date.fromisoformat(args.today) if args.today else date.today()
    cache_dir = Path(cfg.get("cache_dir") or ROOT / "cache" / "price")

    conn = repo = None
    try:
        try:
            conn = connect()
            repo = Repo(conn)
        except Exception:  # noqa: BLE001
            repo = None

        # 周末：不触网，静默退出
        if today.weekday() >= 5:
            _record_skipped(repo, today, pv)
            return 0

        # 交易日判断：指数最新交易日 == 今天 才算交易日
        source = EastmoneyPriceSource(cache_dir=cache_dir)
        try:
            idx = source.daily_index(MARKET_INDEX)
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: 取不到市场日历: {e}", file=sys.stderr)
            return 2

        index_dates = {d.strftime("%Y-%m-%d") for d in idx["date"]}
        dca_due = False
        month_has_run = False
        if repo is not None:
            dca_due = any(is_due(p, today) for p in repo.list_dca())
            month_has_run = repo.month_has_run(today.year, today.month)

        should, force, reason = decide(today, index_dates, dca_due, month_has_run)
        if not should:
            _record_skipped(repo, today, pv)
            return 0

        out = str(cfg.get("output") or ROOT / "runs" / "report.md")
        args2 = ["--config", args.config, "--source", "db", "--push", "--out", out]
        if force:
            args2.append("--force-rebalance")
        print(f"schedule: run ({reason})", file=sys.stderr)
        return run_main(args2)
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
