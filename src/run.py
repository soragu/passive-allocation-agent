"""一条命令生成再平衡报告。

用法：
    python src/run.py --config config/settings.yaml                    # 读 YAML
    python src/run.py --config config/settings.yaml --write-db         # 写进 Oracle
    python src/run.py --config config/settings.yaml --source db        # 从 Oracle 读输入

流程：读输入 → 取价格 → 质量闸门 → plan() → 渲染 → 落盘（并可选写库）。
任何一步失败都会中止、写告警、以非零码退出，不产出/不覆盖报告。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import yaml  # noqa: E402

from datasource import EastmoneyPriceSource  # noqa: E402
from gate import GateIssue, alert_markdown, format_issues, run_gate  # noqa: E402
from notify import alert_markdown as push_alert_markdown  # noqa: E402
from notify import push_report, send_pushplus, send_wecom  # noqa: E402
from portfolio import plan  # noqa: E402
from portfolio.dca import advance as dca_advance  # noqa: E402
from portfolio.dca import dca_shares, due_plans  # noqa: E402
from portfolio.models import (CASH, DcaPlan, Instrument, Policy,  # noqa: E402
                              Portfolio, TargetWeight)
from report import render_report  # noqa: E402

ROOT = SRC.parent
MARKET_INDEX = "000300"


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


def _dca_from_dict(d: dict) -> DcaPlan:
    nd = d.get("next_date")
    return DcaPlan(symbol=str(d["symbol"]), amount=float(d["amount"]),
                   lot=int(d.get("lot", 100)),
                   period=str(d.get("period", "monthly")),
                   next_date=date.fromisoformat(str(nd)) if nd else None)


def _tier(symbol: str, instruments: dict[str, Instrument]) -> str:
    inst = instruments.get(symbol)
    return inst.tier if inst else "core"


def _alert(issues: list[GateIssue], out_path: Path) -> int:
    """写告警文件、打印到 stderr，绝不产出/覆盖报告。返回退出码 2。"""
    for line in format_issues(issues):
        print(f"GATE: {line}", file=sys.stderr)
    alert_path = out_path.parent / "alert.md"
    try:
        alert_path.parent.mkdir(parents=True, exist_ok=True)
        alert_path.write_text(alert_markdown(issues), encoding="utf-8")
        print(f"alert: {alert_path}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: 写告警文件失败: {e}", file=sys.stderr)
    if out_path.exists():
        print(f"report NOT updated; previous file left untouched: {out_path}",
              file=sys.stderr)
    return 2


def _record_run(repo, run_id: str, data_date: str, status: str,
                snap_hash: str | None, version: str) -> None:
    """写 RUN 行；失败只告警，不掩盖原始错误。"""
    if repo is None:
        return
    try:
        repo.save_run(run_id, data_date, status, snap_hash, version)
    except Exception as e:  # noqa: BLE001
        print(f"WARN: RUN 表写入失败: {type(e).__name__}: {e}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成配置再平衡报告")
    ap.add_argument("--config", default=str(ROOT / "config" / "settings.yaml"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--source", choices=["yaml", "db"], default="yaml",
                    help="输入来源：yaml（默认）或 db")
    ap.add_argument("--write-db", action="store_true",
                    help="把 YAML 里的输入写入 Oracle（幂等）")
    ap.add_argument("--push", action="store_true",
                    help="把报告推送到微信（PushPlus 主 / 企微降级，幂等）")
    ap.add_argument("--force-rebalance", action="store_true",
                    help="无视漂移阈值强制再平衡（半年兜底用：threshold 置 0）")
    args = ap.parse_args(argv)

    cfg = load_config(Path(args.config))
    policy = Policy(**{k: v for k, v in (cfg.get("policy") or {}).items()
                       if k in Policy.__dataclass_fields__})
    if getattr(args, "force_rebalance", False):
        policy = replace(policy, threshold=0.0)
    run_id = f"{date.today().isoformat()}-rebalance"
    pv = policy_version(policy)
    out_path = Path(args.out or cfg.get("output") or ROOT / "runs" / "report.md")
    cache_dir = Path(cfg.get("cache_dir") or ROOT / "cache" / "price")

    conn = repo = None
    try:
        if args.source == "db" or args.write_db:
            try:
                from db import Repo, connect
                conn = connect()
                repo = Repo(conn)
                repo.ensure_schema()
            except Exception as e:  # noqa: BLE001
                return _alert([GateIssue("db_unavailable", None,
                                         f"{type(e).__name__}: {e}")], out_path)

        if args.source == "db":
            cash, rows, holdings = repo.load_inputs()
        else:
            cash = float(cfg.get("cash", 0.0))
            rows = cfg["target"]
            holdings = {str(k): float(v) for k, v in (cfg.get("holdings") or {}).items()}
            if args.write_db:
                repo.save_inputs(cash, rows, holdings)

        target, instruments = build_target(rows)

        # 定投计划：db 模式从库读，yaml 模式从配置读
        if args.source == "db":
            dca_plans = repo.list_dca()
        else:
            dca_plans = [_dca_from_dict(d) for d in (cfg.get("dca") or [])]
            if args.write_db:
                for p in dca_plans:
                    repo.upsert_dca(p)

        source = EastmoneyPriceSource(cache_dir=cache_dir)

        # 预期交易日 = 沪深 300 指数的最新交易日
        try:
            index_frame = source.daily_index(MARKET_INDEX)
            expected_date = index_frame["date"].iloc[-1].strftime("%Y-%m-%d")
        except Exception as e:  # noqa: BLE001
            _record_run(repo, run_id, str(date.today()), "failed", None, pv)
            return _alert([GateIssue("calendar_unavailable", MARKET_INDEX,
                                     f"取不到市场日历: {e}")], out_path)
        run_id = f"{expected_date}-rebalance"

        prices: dict[str, float] = {}
        frames = {}
        symbols_to_fetch = list(dict.fromkeys(
            list(instruments) + [p.symbol for p in dca_plans]))
        for symbol in symbols_to_fetch:
            try:
                frame = source.daily(symbol)
            except Exception as e:  # noqa: BLE001
                _record_run(repo, run_id, str(date.today()), "failed", None, pv)
                return _alert([GateIssue("missing_price", symbol,
                                         f"取不到行情: {e}")], out_path)
            frames[symbol] = frame
            prices[symbol] = float(frame["close"].iloc[-1])

        issues = run_gate(frames, target, expected_date, symbols=symbols_to_fetch)
        if issues:
            if repo is not None:
                from db import snapshot_hash
                _record_run(repo, run_id, expected_date, "failed",
                            snapshot_hash(cash, rows, holdings, prices), pv)
            return _alert(issues, out_path)

        portfolio = Portfolio(cash=cash, holdings=holdings)
        result = plan(portfolio, target, prices, instruments, policy)

        ref_date = date.fromisoformat(expected_date)
        due = due_plans(dca_plans, ref_date)
        dca_items = []
        for p in due:
            order = dca_shares(p, prices[p.symbol])
            inst = instruments.get(p.symbol)
            dca_items.append(dict(symbol=p.symbol,
                                  name=inst.name if inst else p.symbol,
                                  amount=p.amount, shares=order.shares,
                                  filled=order.filled))

        total = cash + sum(holdings.get(sym, 0.0) * prices[sym] for sym in prices)
        core_w = sum(t.weight for t in target if _tier(t.symbol, instruments) == "core")
        sat_w = sum(t.weight for t in target if _tier(t.symbol, instruments) == "satellite")
        text = render_report(result, instruments, total, expected_date,
                             dca_items=dca_items,
                             class_weights=(core_w, sat_w))

        if repo:
            try:
                from db import snapshot_hash
                snap_hash = snapshot_hash(cash, rows, holdings, prices)
                for symbol, frame in frames.items():
                    repo.merge_prices(symbol, frame)
                repo.save_run(run_id, expected_date,
                              "ok" if result.feasible else "blocked",
                              snap_hash, pv)
                repo.save_orders(run_id, result.orders)
                repo.save_suggestions(run_id, expected_date, result.orders, prices)
                snap = dict(
                    run_id=run_id, data_date=expected_date, cash=cash,
                    target=rows, holdings=holdings, prices=prices,
                    policy=policy.__dict__, dca_items=dca_items,
                    class_weights=[core_w, sat_w],
                    report_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                )
                repo.save_snapshot(run_id, json.dumps(snap, ensure_ascii=False,
                                                      sort_keys=True),
                                   snap["report_sha256"])
                print(f"db: run {run_id} saved ({len(result.orders)} orders)")
            except Exception as e:  # noqa: BLE001
                return _alert([GateIssue("db_unavailable", None,
                                         f"写库失败: {type(e).__name__}: {e}")], out_path)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")

        if repo and due:
            for p in due:
                repo.set_dca_next(p.symbol, dca_advance(p).next_date)
            print(f"dca: advanced {len(due)} plan(s)")

        if args.push:
            if repo is None:
                print("PUSH FAILED: --push 需要数据库（--source db 或 --write-db）",
                      file=sys.stderr)
                return 2
            token = (os.environ.get("PUSHPLUS_TOKEN") or "").strip()
            webhook = (os.environ.get("WECOM_WEBHOOK") or "").strip()
            channels = []
            if token:
                channels.append(("pushplus", lambda t, c: send_pushplus(token, t, c)))
            if webhook.startswith("https://"):
                channels.append(("wecom", lambda t, c: send_wecom(webhook, t, c)))
            elif webhook:
                print("WARN: WECOM_WEBHOOK 不是合法 URL，降级通道已跳过", file=sys.stderr)
            if not channels:
                print("PUSH FAILED: 没有配置可用的推送通道", file=sys.stderr)
                return 2

            pr = push_report(run_id, f"配置再平衡报告 {expected_date}", text,
                             channels, already_pushed=repo.push_exists,
                             record=repo.save_push)
            print(f"push: {pr.status} (channel={pr.channel}, attempts={pr.attempts})")
            if pr.status == "failed":
                alert_path = out_path.parent / "push_alert.md"
                alert_path.parent.mkdir(parents=True, exist_ok=True)
                alert_path.write_text(push_alert_markdown(run_id, pr), encoding="utf-8")
                print(f"PUSH FAILED: {pr.detail}", file=sys.stderr)
                print(f"alert: {alert_path}", file=sys.stderr)
                return 2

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
