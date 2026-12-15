"""数据质量闸门（fail-closed）。

纯函数，不触网、不碰数据库：只根据「行情帧 + 目标配置 + 预期交易日」判断能不能出结论。
任何一条 issue 都会阻止生成清单，只输出告警。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GateIssue:
    kind: str
    symbol: str | None
    detail: str


def _last_date(df) -> str | None:
    if df is None or len(df) == 0:
        return None
    v = df["date"].iloc[-1]
    return v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v)[:10]


def check_weights(target, tol: float = 1e-6) -> list[GateIssue]:
    """目标权重合计必须为 1。"""
    total = sum(float(t.weight) for t in target)
    if abs(total - 1.0) > tol:
        return [GateIssue("weights_not_100", None, f"目标权重合计 {total:.4f} ≠ 1.0")]
    return []


def check_prices(frames: dict, expected_date: str, symbols=None) -> list[GateIssue]:
    """每个标的都必须有行情，且最新交易日等于预期交易日。"""
    syms = list(symbols) if symbols is not None else list(frames)
    issues: list[GateIssue] = []
    for sym in syms:
        last = _last_date(frames.get(sym))
        if last is None:
            issues.append(GateIssue("missing_price", sym, "无行情数据"))
        elif last != expected_date:
            issues.append(GateIssue("stale_price", sym,
                                    f"最新交易日 {last} ≠ 预期 {expected_date}"))
    return issues


def run_gate(frames: dict, target, expected_date: str, symbols=None) -> list[GateIssue]:
    return check_weights(target) + check_prices(frames, expected_date, symbols)


def format_issues(issues: list[GateIssue]) -> list[str]:
    return [f"{i.kind} | {i.symbol or '-'} | {i.detail}" for i in issues]


def alert_markdown(issues: list[GateIssue]) -> str:
    out = ["# 数据质量告警", "", "本次**未生成**再平衡报告。原因：", ""]
    for i in issues:
        sym = f"标的 {i.symbol}" if i.symbol else "全局"
        out.append(f"- `{i.kind}`（{sym}）：{i.detail}")
    out.append("")
    return "\n".join(out)
