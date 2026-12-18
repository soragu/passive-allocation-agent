"""日频策略规则（#13）：偏股轮次的低估开始与金字塔档位。

纯逻辑：不联网、不碰数据库；行情、估值、日期由调用方传入。
"""
from __future__ import annotations

from datetime import date, timedelta

from trades import suggest_buy_shares

PYRAMID_LEVELS = ((0.08, 1), (0.16, 2), (0.24, 3), (0.32, 2), (0.40, 2))
EPS = 1e-9


def _level_label(level_pct: float) -> str:
    return f"-{int(round(level_pct * 100))}%"


def _iso_date(value):
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()[:10]
    return str(value)[:10]


def evaluate_daily(*, plan, funds, rounds, levels, pending_initial, market) -> dict:
    """执行一次日检，返回 {skipped, reason, suggestions, levels, errors}。

    - 非交易日 / 今日行情未更新 → skipped（不产生任何建议）；
    - 每只偏股基金：没有进行中轮次时看「低估开始」（生成 1 份 initial 建议）；
      有轮次时看金字塔档位（-8/-16/-24/-32/-40 → 1/2/3/2/2 份）；
    - 缺价 / 缺估值 / 数据陈旧 → 该基金不出建议并记录错误；
    - 档位在触发时写入 levels（即使金额不足一手、未生成建议）。
    """
    market = market or {}
    run_date = market.get("run_date")
    data_date = market.get("data_date")
    if not data_date or not run_date:
        return {"skipped": True, "reason": "缺少交易日数据，未执行检查",
                "suggestions": [], "levels": [], "errors": []}
    if run_date != data_date:
        return {"skipped": True,
                "reason": f"非交易日或今日行情未更新（最新交易日 {data_date}），未执行检查",
                "suggestions": [], "levels": [], "errors": []}

    prices = market.get("prices") or {}
    scores = market.get("scores") or {}
    round_by_symbol = {r["symbol"]: r for r in (rounds or [])}
    triggered: dict[int, set[float]] = {}
    for lv in (levels or []):
        if lv.get("kind") == "pyramid":
            triggered.setdefault(int(lv["round_id"]), set()).add(
                round(float(lv["level_pct"]), 4))
    pending_initial = set(pending_initial or ())
    start_pct = float(plan.get("start_pct", 0.30))
    high_pct = float(plan.get("high_pct", 0.70))
    total = float(plan.get("total_capital") or 0)
    monthly = float(plan.get("monthly_amount") or 0)
    equity_count = sum(1 for f in (funds or []) if f.get("bucket") == "equity") or 1
    weekly_each = monthly / 4.0 / equity_count

    suggestions: list[dict] = []
    new_levels: list[dict] = []
    round_updates: list[dict] = []
    errors: list[str] = []

    for fund in funds or []:
        if fund.get("bucket") != "equity":
            continue
        symbol = fund["symbol"]
        name = fund.get("name", symbol)
        venue = fund.get("venue") or "etf"
        index_code = fund.get("index_code")

        price_info = prices.get(symbol) or {}
        price = price_info.get("price")
        if price is None or float(price) <= 0:
            errors.append(f"{symbol}（{name}）缺少最新行情，跳过")
            continue
        price = float(price)
        if price_info.get("date") != data_date:
            errors.append(
                f"{symbol}（{name}）行情日期 {price_info.get('date') or '未知'} "
                f"不是最新交易日 {data_date}，跳过")
            continue

        score_info = scores.get(index_code) if index_code else None
        if not score_info:
            errors.append(
                f"{symbol}（{name}）缺少估值数据（{index_code or '无指数'}），跳过")
            continue
        if score_info.get("date") != data_date:
            errors.append(
                f"{symbol}（{name}）估值日期 {score_info.get('date') or '未知'} "
                f"不是最新交易日 {data_date}，跳过")
            continue
        score = score_info.get("score")
        if score is None:
            errors.append(f"{symbol}（{name}）估值数据不足，跳过")
            continue
        score = float(score)

        unit_amount = float(fund.get("weight") or 0) * total / 10.0

        round_row = round_by_symbol.get(symbol)
        if round_row is None:
            if symbol in pending_initial:
                continue
            if score <= start_pct + EPS:
                shares = suggest_buy_shares(unit_amount, price, venue)
                if shares is None:
                    errors.append(
                        f"{symbol}（{name}）首次买入金额不足一手，未生成建议")
                    continue
                suggestions.append(dict(
                    symbol=symbol, name=name, bucket="equity", action="buy",
                    kind="initial", shares=shares, price=price, units=1))
            continue

        round_id = int(round_row["round_id"])
        base = float(round_row["base_price"])

        # 周定投：到期日 <= 数据日期、且综合分位 < 高估阈值才买；
        # 高估期间不买也不推进（回落后下一次检查继续）；生成后按数据日期 + 7 推进。
        next_due = _iso_date(round_row.get("next_dca_on"))
        if next_due and next_due <= data_date and score < high_pct:
            shares = suggest_buy_shares(weekly_each, price, venue)
            new_due = (date.fromisoformat(data_date) + timedelta(days=7)).isoformat()
            round_updates.append(dict(round_id=round_id, next_dca_on=new_due))
            if shares is None:
                errors.append(f"{symbol}（{name}）周定投金额不足一手，本周未买入")
            else:
                suggestions.append(dict(
                    symbol=symbol, name=name, bucket="equity", action="buy",
                    kind="dca", shares=shares, price=price, round_id=round_id))

        seen = triggered.get(round_id, set())
        for level_pct, units in PYRAMID_LEVELS:
            key = round(level_pct, 4)
            if key in seen:
                continue
            if price > base * (1.0 - level_pct) + EPS:
                continue
            amount = units * unit_amount
            shares = suggest_buy_shares(amount, price, venue)
            new_levels.append(dict(
                round_id=round_id, kind="pyramid", level_pct=key, price=price,
                shares=float(shares or 0.0), units=units))
            if shares is None:
                errors.append(
                    f"{symbol}（{name}）{_level_label(level_pct)} 档金额不足一手，未生成建议")
                continue
            suggestions.append(dict(
                symbol=symbol, name=name, bucket="equity", action="buy",
                kind="pyramid", shares=shares, price=price, round_id=round_id,
                level_pct=key, units=units))

    return {"skipped": False, "reason": "", "suggestions": suggestions,
            "levels": new_levels, "round_updates": round_updates, "errors": errors}
