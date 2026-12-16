"""录入页校验：纯函数，不碰网络与数据库。

所有函数返回 (parsed, errors)：errors 非空即拒绝写入。
"""
from __future__ import annotations

from datetime import date

CASH = "cash"
LOT = 100
PERIODS = ("monthly", "weekly")
ASSET_CLASSES = ("equity", "bond", "cash")
TIERS = ("core", "satellite")


def validate_cash(raw) -> tuple[float | None, list[str]]:
    txt = str(raw if raw is not None else "").strip()
    if not txt:
        return None, ["现金不能为空"]
    try:
        value = float(txt)
    except ValueError:
        return None, [f"现金必须是数字：{txt!r}"]
    if value < 0:
        return None, [f"现金不能为负：{value}"]
    return value, []


def validate_holdings(rows, pool) -> tuple[dict[str, int], list[str]]:
    holdings: dict[str, int] = {}
    errors: list[str] = []
    for r in rows:
        sym = str(r.get("symbol") or "").strip()
        if not sym:
            continue
        if sym not in pool:
            errors.append(f"持仓 {sym} 不在可选池内")
            continue
        raw = str(r.get("shares") or "").strip()
        try:
            shares = int(raw)
        except ValueError:
            errors.append(f"持仓 {sym} 份额必须是整数：{raw!r}")
            continue
        if shares < 0:
            errors.append(f"持仓 {sym} 份额不能为负：{shares}")
            continue
        if shares % LOT != 0:
            errors.append(f"持仓 {sym} 份额 {shares} 不是 {LOT} 的整数倍")
            continue
        if sym in holdings:
            errors.append(f"持仓 {sym} 重复")
            continue
        holdings[sym] = shares
    return holdings, errors


def validate_target(rows, pool) -> tuple[list[dict], list[str]]:
    out: list[dict] = []
    errors: list[str] = []
    total = 0.0
    seen: set[str] = set()
    for r in rows:
        sym = str(r.get("symbol") or "").strip()
        if not sym:
            continue
        if sym != CASH and sym not in pool:
            errors.append(f"目标配置 {sym} 不在可选池内")
            continue
        if sym in seen:
            errors.append(f"目标配置 {sym} 重复")
            continue
        seen.add(sym)
        try:
            weight = float(str(r.get("weight")).strip())
        except (TypeError, ValueError):
            errors.append(f"目标配置 {sym} 权重必须是数字（0~1）")
            continue
        if weight < 0 or weight > 1:
            errors.append(f"目标配置 {sym} 权重必须在 0~1 之间：{weight}")
            continue
        cls = str(r.get("asset_class") or "equity").strip()
        tier = str(r.get("tier") or "core").strip()
        if cls not in ASSET_CLASSES:
            errors.append(f"目标配置 {sym} 资产类别非法：{cls}")
        if tier not in TIERS:
            errors.append(f"目标配置 {sym} 核心/卫星非法：{tier}")
        total += weight
        name = "现金" if sym == CASH else (pool.get(sym) or sym)
        out.append(dict(symbol=sym, name=name, asset_class=cls, tier=tier,
                        weight=weight))
    if abs(total - 1.0) > 1e-6:
        errors.append(f"权重合计 {total:.4f} ≠ 1.0（100%）")
    return out, errors


def validate_dca(rows, pool) -> tuple[list[dict], list[str]]:
    out: list[dict] = []
    errors: list[str] = []
    seen: set[str] = set()
    for r in rows:
        sym = str(r.get("symbol") or "").strip()
        if not sym:
            continue
        if sym not in pool:
            errors.append(f"定投 {sym} 不在可选池内")
            continue
        if sym in seen:
            errors.append(f"定投 {sym} 重复")
            continue
        seen.add(sym)
        try:
            amount = float(str(r.get("amount")).strip())
        except (TypeError, ValueError):
            errors.append(f"定投 {sym} 金额必须是数字")
            continue
        if amount <= 0:
            errors.append(f"定投 {sym} 金额必须大于 0：{amount}")
            continue
        period = str(r.get("period") or "monthly").strip()
        if period not in PERIODS:
            errors.append(f"定投 {sym} 周期非法：{period}")
        raw_lot = str(r.get("lot") or "100").strip()
        try:
            lot = int(raw_lot)
        except ValueError:
            errors.append(f"定投 {sym} 手数必须是整数：{raw_lot!r}")
            continue
        if lot <= 0 or lot % LOT != 0:
            errors.append(f"定投 {sym} 手数必须是 {LOT} 的正整数倍：{lot}")
            continue
        nxt = str(r.get("next_date") or "").strip()
        next_date = None
        if nxt:
            try:
                next_date = date.fromisoformat(nxt)
            except ValueError:
                errors.append(f"定投 {sym} 日期应为 YYYY-MM-DD：{nxt!r}")
                continue
        out.append(dict(symbol=sym, amount=amount, period=period, lot=lot,
                        next_date=next_date))
    return out, errors


def validate_form(form: dict, pool: dict) -> tuple[dict | None, list[str]]:
    cash, e1 = validate_cash(form.get("cash", ""))
    holdings, e2 = validate_holdings(form.get("holdings", []), pool)
    target, e3 = validate_target(form.get("target", []), pool)
    dca, e4 = validate_dca(form.get("dca", []), pool)
    errors = e1 + e2 + e3 + e4
    if errors:
        return None, errors
    return dict(cash=cash, holdings=holdings, target=target, dca=dca), []
