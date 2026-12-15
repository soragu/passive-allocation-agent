"""一条命令生成再平衡报告。

用法：
    python src/run.py --config config/settings.yaml                    # 读 YAML
    python src/run.py --config config/settings.yaml --write-db         # 写进 Oracle
    python src/run.py --config config/settings.yaml --source db        # 从 Oracle 读输入

流程：读输入 → 取价格 → plan() → 渲染 → 落盘（并可选写库）。
取数失败时打印错误并以非零码退出，不写报告。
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

import yaml  # noqa: E402

from datasource import EastmoneyPriceSource  # noqa: E402
from portfolio import plan  # noqa: E402
from portfolio.models import (CASH, Instrument, Policy, Portfolio,  # noqa: E402
                              TargetWeight)
from report import render_report  # noqa: E402

ROOT = SRC.parent


def load_config(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"config not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for key in ("target",):
        if key not in data:
            raise ValueError(f"config missing key: {key}")
    return data


def build_target(rows: list[dict]) -> tuple[list[TargetWeight], dict[str, Instrument]]:
    target, instruments = [], {}
    for item in rows:
        symbol = str(item["symbol"])
        target.append(TargetWeight(symbol, float(item["weight"])))
        if symbol != CASH:
            instruments[symbol] = Instrument(
                symbol=symbol,
                name=item.get("name", symbol),
                asset_class=item.get("asset_class", "equity"),
                tier=item.get("tier", "core"),
            )
    return target, instruments


def policy_version(policy: Policy) -> str:
    blob = json.dumps(policy.__dict__, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成配置再平衡报告")
    ap.add_argument("--config", default=str(ROOT / "config" / "settings.yaml"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--source", choices=["yaml", "db"], default="yaml",
                    help="输入来源：yaml（默认）或 db")
    ap.add_argument("--write-db", action="store_true",
                    help="把 YAML 里的输入写入 Oracle（幂等）")
    args = ap.parse_args(argv)

    cfg = load_config(Path(args.config))
    policy = Policy(**{k: v for k, v in (cfg.get("policy") or {}).items()
                       if k in Policy.__dataclass_fields__})
    out_path = Path(args.out or cfg.get("output") or ROOT / "runs" / "report.md")
    cache_dir = Path(cfg.get("cache_dir") or ROOT / "cache" / "price")

    conn = repo = None
    if args.source == "db" or args.write_db:
        from db import Repo, connect
        conn = connect()
        repo = Repo(conn)
        repo.ensure_schema()

    try:
        if args.source == "db":
            cash, rows, holdings = repo.load_inputs()
        else:
            cash = float(cfg.get("cash", 0.0))
            rows = cfg["target"]
            holdings = {str(k): float(v) for k, v in (cfg.get("holdings") or {}).items()}
            if args.write_db:
                repo.save_inputs(cash, rows, holdings)

        target, instruments = build_target(rows)

        prices: dict[str, float] = {}
        frames = {}
        dates: list[str] = []
        source = EastmoneyPriceSource(cache_dir=cache_dir)
        for symbol in instruments:
            try:
                frame = source.daily(symbol)
            except Exception as e:  # noqa: BLE001
                print(f"ERROR: 取不到 {symbol} 的行情：{e}", file=sys.stderr)
                if out_path.exists():
                    print(f"ERROR: report NOT updated; previous file left untouched: {out_path}",
                          file=sys.stderr)
                return 2
            frames[symbol] = frame
            prices[symbol] = float(frame["close"].iloc[-1])
            dates.append(frame["date"].iloc[-1].strftime("%Y-%m-%d"))

        portfolio = Portfolio(cash=cash, holdings=holdings)
        result = plan(portfolio, target, prices, instruments, policy)
        total = cash + sum(holdings.get(sym, 0.0) * prices[sym] for sym in prices)
        data_date = max(dates) if dates else "-"
        text = render_report(result, instruments, total, data_date)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")

        if repo:
            from db import snapshot_hash
            run_id = f"{data_date}-rebalance"
            for symbol, frame in frames.items():
                repo.merge_prices(symbol, frame)
            repo.save_run(run_id, data_date,
                          "ok" if result.feasible else "blocked",
                          snapshot_hash(cash, rows, holdings, prices),
                          policy_version(policy))
            repo.save_orders(run_id, result.orders)
            print(f"db: run {run_id} saved ({len(result.orders)} orders)")

        print(f"report: {out_path}")
        print(f"total: {total:,.2f}  cash: {cash:,.2f}  "
              f"orders: {len(result.orders)}  violations: {len(result.violations)}")
        if not result.feasible:
            print("WARN: plan not feasible, see 诊断 section", file=sys.stderr)
        return 0
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
