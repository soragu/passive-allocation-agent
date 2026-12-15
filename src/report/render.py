"""把一次决策的结果渲染成 Markdown。

只做渲染：不取数、不决策、不写文件（写文件在 run.py）。
输出必须是确定性的——不含时间戳、不依赖字典顺序。
"""
from __future__ import annotations

from portfolio.models import CASH, Instrument, Plan

VIOLATION_TEXT = {
    "weights_not_100": "目标权重合计不等于 100%",
    "unknown_target_symbol": "目标里出现未登记的标的",
    "untracked_holding": "账户里有目标之外的持仓（拒绝出单）",
    "missing_price": "缺少价格",
    "core_below_min": "核心权重低于下限",
    "satellite_above_max": "卫星权重高于上限",
    "negative_cash": "现金为负或交易后现金为负",
    "empty_account": "账户总值为 0",
}
PERCENT_KINDS = {"weights_not_100", "core_below_min", "satellite_above_max"}


def _pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def _money(x: float) -> str:
    return f"{x:,.2f}"


def render_report(plan: Plan, instruments: dict[str, Instrument],
                  total: float, data_date: str,
                  dca_items: list[dict] | None = None,
                  class_weights: tuple[float, float] | None = None) -> str:
    out: list[str] = []
    out.append("# 配置再平衡报告")
    out.append("")
    out.append(f"- 数据日期：{data_date}")
    out.append(f"- 账户总值：{_money(total)}")
    out.append(f"- 可用现金：{_money(plan.cash_before)}")
    out.append(f"- 交易后现金：{_money(plan.cash_after)}")
    out.append(f"- 可行：{'是' if plan.feasible else '否'}")
    if class_weights is not None:
        out.append(f"- 目标核心 / 卫星：{_pct(class_weights[0])} / {_pct(class_weights[1])}")
    out.append("")

    out.append("## 配置与漂移")
    out.append("")
    out.append("| 标的 | 名称 | 当前权重 | 目标权重 | 漂移 |")
    out.append("|---|---|---:|---:|---:|")
    for pos in plan.positions:
        if pos.symbol == CASH:
            name = "现金"
        else:
            inst = instruments.get(pos.symbol)
            name = inst.name if inst else pos.symbol
        out.append(f"| {pos.symbol} | {name} | {_pct(pos.weight)} | "
                   f"{_pct(pos.weight - pos.drift)} | {pos.drift * 100:+.2f}% |")
    out.append("")

    if dca_items is not None:
        out.append("## 本期定投")
        out.append("")
        if dca_items:
            out.append("| 标的 | 金额 | 可买份额 | 实际金额 |")
            out.append("|---|---:|---:|---:|")
            for it in dca_items:
                out.append(f"| {it['symbol']} | {_money(it['amount'])} | "
                           f"{it['shares']} | {_money(it['filled'])} |")
        else:
            out.append("本期无到期定投计划。")
        out.append("")

    out.append("## 再平衡清单")
    out.append("")
    if plan.orders:
        out.append("| 动作 | 标的 | 金额 | 份额 |")
        out.append("|---|---|---:|---:|")
        for o in plan.orders:
            action = "卖出" if o.action == "sell" else "买入"
            out.append(f"| {action} | {o.symbol} | {_money(o.filled)} | {o.shares} |")
    else:
        out.append("无交易（漂移在阈值内，或缺口不足一手 / 低于最小交易额）。")
    out.append("")

    out.append("## 诊断")
    out.append("")
    if plan.violations:
        for v in plan.violations:
            text = VIOLATION_TEXT.get(v.kind, v.kind)
            detail = []
            if v.symbol:
                detail.append(f"标的 {v.symbol}")
            if v.kind in PERCENT_KINDS:
                if v.actual is not None:
                    detail.append(f"实际 {_pct(v.actual)}")
                if v.limit is not None:
                    detail.append(f"阈值 {_pct(v.limit)}")
            else:
                if v.actual is not None:
                    detail.append(f"实际 {v.actual:.4f}")
                if v.limit is not None:
                    detail.append(f"阈值 {v.limit:.4f}")
            suffix = f"（{'，'.join(detail)}）" if detail else ""
            out.append(f"- {text}{suffix}")
    else:
        out.append("- 无")
    out.append("")

    out.append("## 免责声明")
    out.append("")
    out.append("> 本报告由个人工具基于公开数据自动生成，仅供本人参考，不构成投资建议。")
    out.append("")
    return "\n".join(out)
