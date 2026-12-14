"""定投：固定金额 → 份额。纯函数。

core_satellite 的校验已并入 plan() 的 violations；dca_series 已删除（它是测试夹具，不该住 src）。
"""
from __future__ import annotations

from .models import DcaPlan, Order


def dca_shares(plan: DcaPlan, price: float) -> Order:
    """按固定金额定投：份额 = 金额 / 价格，向下取整到一手。"""
    if price <= 0:
        raise ValueError("price must be positive")
    shares = int(plan.amount / price / plan.lot) * plan.lot
    return Order(symbol=plan.symbol, action="buy", value=plan.amount,
                 shares=shares, filled=shares * price)
