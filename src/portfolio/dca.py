"""定投：固定金额 → 份额；到期判断与日期推进。纯函数，不碰数据库。"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import replace
from datetime import date, timedelta

from .models import DcaPlan, Order


def dca_shares(plan: DcaPlan, price: float) -> Order:
    """按固定金额定投：份额 = 金额 / 价格，向下取整到一手。"""
    if price <= 0:
        raise ValueError("price must be positive")
    shares = int(plan.amount / price / plan.lot) * plan.lot
    return Order(symbol=plan.symbol, action="buy", value=plan.amount,
                 shares=shares, filled=shares * price)


def is_due(plan: DcaPlan, today: date) -> bool:
    """到应买日（含）即视为到期。未排期的不算到期。"""
    return plan.next_date is not None and plan.next_date <= today


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(d.day, monthrange(y, m)[1]))


def advance(plan: DcaPlan) -> DcaPlan:
    """按周期推进到下一个应买日（未排期则原样返回）。"""
    if plan.next_date is None:
        return plan
    if plan.period == "weekly":
        nxt = plan.next_date + timedelta(days=7)
    else:  # monthly（默认）
        nxt = _add_months(plan.next_date, 1)
    return replace(plan, next_date=nxt)


def due_plans(plans: list[DcaPlan], today: date) -> list[DcaPlan]:
    return [p for p in plans if is_due(p, today)]
