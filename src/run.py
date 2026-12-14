"""一条命令生成再平衡报告（ticket 01 的 tracer bullet）。

用法：
    python src/run.py --config config/settings.yaml

流程：读配置 → 取价格 → plan() → 渲染 → 落盘。
取数失败时打印错误并以非零码退出，不写报告。
"""
from __future__ import annotations

import argparse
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
    for key in ("cash", "target", "holdings"):
        if key not in data:
            raise ValueError(f"config missing key: {key}")
    return data


def build_target(cfg: dict) -> tuple[list[TargetWeight], dict[str, Instrument]]:
    target, instruments = [], {}
    for item in cfg["target"]:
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成配置再平衡报告")
    ap.add_argument("--config", default=str(ROOT / "config" / "settings.yaml"))
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    cfg = load_config(Path(args.config))
    target, instruments = build_target(cfg)
    policy = Policy(**{k: v for k, v in (cfg.get("policy") or {}).items()
                       if k in Policy.__dataclass_fields__})
    out_path = Path(args.out or cfg.get("output") or ROOT / "runs" / "report.md")
    cache_dir = Path(cfg.get("cache_dir") or ROOT / "cache" / "price")

    prices: dict[str, float] = {}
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
        prices[symbol] = float(frame["close"].iloc[-1])
        dates.append(frame["date"].iloc[-1].strftime("%Y-%m-%d"))

    holdings = {str(k): float(v) for k, v in (cfg.get("holdings") or {}).items()}
    portfolio = Portfolio(cash=float(cfg["cash"]), holdings=holdings)

    result = plan(portfolio, target, prices, instruments, policy)

    total = portfolio.cash + sum(
        holdings.get(sym, 0.0) * prices[sym] for sym in prices if sym in holdings
    )
    text = render_report(result, instruments, total, max(dates) if dates else "-")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")

    print(f"report: {out_path}")
    print(f"total: {total:,.2f}  cash: {portfolio.cash:,.2f}  "
          f"orders: {len(result.orders)}  violations: {len(result.violations)}")
    if not result.feasible:
        print("WARN: plan not feasible, see 诊断 section", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
