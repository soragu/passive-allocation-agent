"""每日检查与条件推送（#18）：手动/计划任务共用的日检实现。

- 只对 active 计划运行；非交易日 / 今日行情未更新 → 不产生任何建议；
- 有新建议（待确认）时聚合为一条推送（PushPlus 主通道、企业微信降级）；
- 无新建议不推送；不触发再平衡。
"""
from __future__ import annotations

import os

from strategy import evaluate_daily

ACTION_LABELS = {"buy": "买入", "sell": "卖出"}
KIND_LABELS = {"initial": "低估开始", "pyramid": "金字塔", "tp": "止盈",
               "dca": "周定投", "rebalance": "再平衡"}


def run_daily(repo, plan, market_provider) -> dict:
    """运行一次日检并落库；返回摘要。"""
    if plan is None or plan.get("status") != "active":
        return {"ran": False, "skipped": False, "reason": "计划不存在或不是进行中",
                "new": 0, "suggestions": [], "errors": []}
    plan_id = int(plan["plan_id"])
    funds = repo.plan_funds(plan_id)
    equity = [f for f in funds if f.get("bucket") == "equity"]
    market = market_provider(equity)
    trades = repo.trades(plan_id)
    pending_initial = {t["symbol"] for t in trades
                       if t.get("status") == "pending" and t.get("kind") == "initial"}
    result = evaluate_daily(
        plan=plan, funds=funds, rounds=repo.active_rounds(plan_id),
        levels=repo.round_levels(plan_id), pending_initial=pending_initial,
        market=market, holdings=repo.holdings_map(),
        confirmed_trades=[t for t in trades if t.get("status") == "confirmed"])
    if result["skipped"]:
        return {"ran": False, "skipped": True, "reason": result["reason"],
                "new": 0, "suggestions": [], "errors": []}
    suggestions = result["suggestions"]
    levels = result["levels"]
    round_updates = result.get("round_updates") or []
    if suggestions or levels or round_updates:
        repo.add_suggestions(plan_id, suggestions, levels, round_updates)
    return {"ran": True, "skipped": False, "reason": "",
            "new": len(suggestions), "suggestions": suggestions,
            "errors": result.get("errors") or []}


def format_push(result: dict) -> str:
    lines = [f"定投计划日检：新建议 {result.get('new', 0)} 条"]
    for s in result.get("suggestions") or []:
        action = ACTION_LABELS.get(s.get("action"), s.get("action"))
        kind = KIND_LABELS.get(s.get("kind"), s.get("kind"))
        lines.append(
            f"- {kind} {action} {s.get('name', '')}({s.get('symbol', '')}) "
            f"{float(s.get('shares') or 0):.2f} 份 @ {float(s.get('price') or 0):.3f}")
    if result.get("errors"):
        lines.append("提示：" + "；".join(result["errors"]))
    return "\n".join(lines)


def push_daily(result: dict, env=None, pushplus_send=None, wecom_send=None) -> bool:
    """有新建议才推；PushPlus 主通道、企业微信降级；成功返回 True。"""
    if not result.get("ran") or int(result.get("new") or 0) <= 0:
        return False
    env = env if env is not None else os.environ
    text = format_push(result)
    title = "定投计划新建议"
    errors: list[str] = []
    if env.get("PUSHPLUS_TOKEN"):
        try:
            if pushplus_send is None:
                from notify import send_pushplus as pushplus_send
            pushplus_send(env["PUSHPLUS_TOKEN"], title, text)
            return True
        except Exception as e:  # noqa: BLE001
            errors.append(f"pushplus: {e}")
    if env.get("WECOM_WEBHOOK"):
        try:
            if wecom_send is None:
                from notify import send_wecom as wecom_send
            wecom_send(env["WECOM_WEBHOOK"], title, text)
            return True
        except Exception as e:  # noqa: BLE001
            errors.append(f"wecom: {e}")
    if errors:
        print("push failed: " + "; ".join(errors))
    return False


def main(argv: list[str] | None = None) -> int:
    import argparse
    from pathlib import Path

    ap = argparse.ArgumentParser(description="定投计划每日检查（交易日收盘后运行）")
    ap.add_argument("--no-push", action="store_true", help="只落库建议，不推送")
    args = ap.parse_args(argv)

    from dotenv import load_dotenv
    load_dotenv()

    root = Path(__file__).resolve().parent.parent
    import sys
    if str(root / "src") not in sys.path:
        sys.path.insert(0, str(root / "src"))
    from db import Repo, connect
    from webapp.app import _load_settings, _make_market_provider

    conn = connect()
    repo = Repo(conn)
    try:
        plan = repo.latest_plan()
        if plan is None or plan.get("status") != "active":
            print("no active plan")
            return 0
        result = run_daily(repo, plan, _make_market_provider(_load_settings()))
        if result.get("skipped"):
            print(result["reason"])
            return 0
        print(f"new suggestions: {result['new']}")
        for e in result.get("errors") or []:
            print("  note:", e)
        if not args.no_push:
            print("pushed:", push_daily(result))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
