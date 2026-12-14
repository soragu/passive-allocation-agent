"""决策入口：唯一的对外决策函数。

plan() 内部完成：目标校验 → 账户对账 → 估值 → 漂移 → 先卖后买的订单 → 现金流可行性。
中间态（positions / breaches）随计划一起返回，调用方不需要再算一遍。
"""
from __future__ import annotations

from .models import (CASH, Instrument, Order, Plan, Policy, Portfolio,
                     Position, TargetWeight, Violation)

# 这些违规会阻止出单；cash_off_target 只是提示，不拦截。
CRITICAL = frozenset({
    "weights_not_100",
    "unknown_target_symbol",
    "untracked_holding",
    "missing_price",
    "core_below_min",
    "satellite_above_max",
    "negative_cash",
    "empty_account",
})


def _tier(symbol: str, instruments: dict[str, Instrument]) -> str:
    inst = instruments.get(symbol)
    return inst.tier if inst else "core"


def _blocked(cash_before: float, violations: list[Violation]) -> Plan:
    return Plan(positions=(), breaches=(), orders=(),
                cash_before=cash_before, cash_after=cash_before,
                violations=tuple(violations), feasible=False)


def plan(portfolio: Portfolio, target: list[TargetWeight],
         prices: dict[str, float], instruments: dict[str, Instrument],
         policy: Policy | None = None) -> Plan:
    policy = policy or Policy()
    violations: list[Violation] = []

    # 1) 目标权重合计必须 100%
    wsum = sum(t.weight for t in target)
    if abs(wsum - 1.0) > 1e-6:
        violations.append(Violation("weights_not_100", None, wsum, 1.0))

    # 2) 目标里出现了未登记的标的
    for t in target:
        if t.symbol != CASH and t.symbol not in instruments:
            violations.append(Violation("unknown_target_symbol", t.symbol))

    # 3) 账户里有目标之外的持仓 → 配置错误，必须拒绝而不是静默稀释
    target_syms = {t.symbol for t in target} | {CASH}
    for sym in portfolio.holdings:
        if sym not in target_syms:
            violations.append(Violation("untracked_holding", sym))

    # 4) 目标标的缺价
    for t in target:
        if t.symbol == CASH:
            continue
        if not prices.get(t.symbol):
            violations.append(Violation("missing_price", t.symbol))

    # 5) 核心 / 卫星区间
    core_w = sum(t.weight for t in target if _tier(t.symbol, instruments) == "core")
    sat_w = sum(t.weight for t in target if _tier(t.symbol, instruments) == "satellite")
    if core_w < policy.core_min:
        violations.append(Violation("core_below_min", None, core_w, policy.core_min))
    if sat_w > policy.sat_max:
        violations.append(Violation("satellite_above_max", None, sat_w, policy.sat_max))

    # 6) 负现金
    if portfolio.cash < 0:
        violations.append(Violation("negative_cash", CASH, portfolio.cash, 0.0))

    # 只对「被跟踪的」标的估值；未跟踪标的已在上面记为违规
    values = {sym: shares * prices[sym]
              for sym, shares in portfolio.holdings.items()
              if sym in target_syms and sym in prices}
    total = portfolio.cash + sum(values.values())
    if total <= 0:
        violations.append(Violation("empty_account", None, total, 0.0))

    if any(v.kind in CRITICAL for v in violations):
        return _blocked(portfolio.cash, violations)

    # 7) 权重与漂移
    positions = []
    for t in target:
        actual = portfolio.cash / total if t.symbol == CASH else values.get(t.symbol, 0.0) / total
        positions.append(Position(t.symbol, actual, actual - t.weight))

    # 8) 订单：先卖后买，按阈值与最小交易额过滤
    sells: list[Order] = []
    buys: list[Order] = []
    for t in target:
        if t.symbol == CASH:
            continue
        gap = values.get(t.symbol, 0.0) - total * t.weight
        if abs(gap) <= policy.threshold * total:
            continue
        if abs(gap) < policy.min_trade:
            continue
        px = prices[t.symbol]
        shares = int(abs(gap) / px / policy.lot) * policy.lot
        if shares <= 0:
            continue
        order = Order(t.symbol, "sell" if gap > 0 else "buy",
                      abs(gap), shares, shares * px)
        (sells if gap > 0 else buys).append(order)

    orders = tuple(sells + buys)
    cash_after = (portfolio.cash
                  + sum(o.filled for o in orders if o.action == "sell")
                  - sum(o.filled for o in orders if o.action == "buy"))

    # 9) 现金流可行性
    if cash_after < -1e-6:
        violations.append(Violation("negative_cash", CASH, cash_after, 0.0))
        return _blocked(portfolio.cash, violations)

    breaches = tuple(p.symbol for p in positions
                     if abs(p.drift) > policy.threshold + 1e-12)
    return Plan(positions=tuple(positions), breaches=breaches, orders=orders,
                cash_before=portfolio.cash, cash_after=cash_after,
                violations=tuple(violations), feasible=True)
