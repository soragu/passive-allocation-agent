"""成交建议与成交确认的纯逻辑（不触网、不碰数据库）。

- 建议份额：场内 ETF 按 100 股向下取整、不足一手不出建议；场外按金额 / 价格（份额 2 位小数）。
- 成交确认：校验现金 / 持仓并给出新的现金与持仓；错误消息为可直接展示的中文。
- 初始买满建议：仅黄金与债券/红利桶（偏股桶的首次建仓在后续规则里）。
"""
from __future__ import annotations

import math


class TradeError(Exception):
    """成交确认被拒绝（消息可直接展示给用户）。"""


def suggest_buy_shares(amount, price, venue):
    """按金额与价格算建议买入份额；不足一手 / 非法输入返回 None。"""
    if amount is None or price is None:
        return None
    try:
        amount = float(amount)
        price = float(price)
    except (TypeError, ValueError):
        return None
    if amount <= 0 or price <= 0:
        return None
    if venue == "etf":
        shares = int(math.floor(amount / price / 100.0)) * 100
        return float(shares) if shares > 0 else None
    shares = round(amount / price + 1e-12, 2)
    return shares if shares > 0 else None


def suggest_sell_shares(original_shares, ratio, held, venue):
    """按原始仓位比例算卖出份额；场内向下取整到 100 股、场外 2 位小数，且不超过持仓。"""
    try:
        original_shares = float(original_shares)
        ratio = float(ratio)
        held = float(held or 0)
    except (TypeError, ValueError):
        return None
    if original_shares <= 0 or ratio <= 0 or held <= 0:
        return None
    want = original_shares * ratio
    if venue == "etf":
        shares = float(int(math.floor(want / 100.0)) * 100)
    else:
        shares = round(want + 1e-12, 2)
    shares = min(shares, held)
    return shares if shares > 0 else None


def confirm_effect(action: str, shares: float, price: float, cash: float, held: float):
    """校验一笔成交并返回 (error, new_cash, new_held)。"""
    try:
        shares = float(shares)
        price = float(price)
        cash = float(cash or 0.0)
        held = float(held or 0.0)
    except (TypeError, ValueError):
        return ("成交价与份额必须是数字", None, None)
    if shares <= 0:
        return ("成交份额必须大于 0", None, None)
    if price <= 0:
        return ("成交价必须大于 0", None, None)
    amount = shares * price
    if action == "buy":
        if amount > cash + 1e-6:
            return (f"现金不足：需要 {amount:.2f} 元，可用现金 {cash:.2f} 元", None, None)
        return (None, cash - amount, held + shares)
    if action == "sell":
        if shares > held + 1e-6:
            return (f"卖出份额超过持仓：拟卖 {shares:g}，当前持仓 {held:g}", None, None)
        return (None, cash + amount, held - shares)
    return ("未知的买卖方向", None, None)


def initial_offers(rows, catalog):
    """黄金 / 债券 / 红利桶的初始买满建议。

    rows: plan_summary 的行（symbol / name / bucket / venue / initial）。
    返回 (trades, errors)；trades 每项：symbol / bucket / action / kind / shares / price。
    """
    trades: list[dict] = []
    errors: list[str] = []
    for row in rows or []:
        if row.get("bucket") == "equity":
            continue
        symbol = row["symbol"]
        info = (catalog or {}).get(symbol)
        price = getattr(info, "price", None)
        if price is None or float(price) <= 0:
            errors.append(f"{symbol}（{row.get('name', '')}）缺少最新价格，无法生成初始买入建议")
            continue
        shares = suggest_buy_shares(row.get("initial"), price, row.get("venue") or "etf")
        if shares is None:
            errors.append(f"{symbol}（{row.get('name', '')}）初始买入金额不足一手，无法生成建议")
            continue
        trades.append(dict(symbol=symbol, bucket=row.get("bucket"), action="buy",
                           kind="initial", shares=shares, price=float(price)))
    return trades, errors
