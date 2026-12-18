"""基金池与选基校验（纯逻辑；数据源由调用方提供）。

分类口径（2026-12-18 确认）：
- 偏股指数基金：类型为「指数型-股票」/「指数型-海外股票」，名称不含「增强」
- 黄金 ETF：类型为「指数型-其他」且名称含「黄金」
- 债券：类型含「债券」或「固收」（指数型债券与任意债券型都允许）
- 红利：名称匹配 5 个红利指数（上证红利 / 中证红利 / 央企红利 / 沪深300红利 / 红利低波）

本模块不联网、不碰数据库；`build_catalog` 把数据源的行拼成目录，其余为纯函数。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from valuation import match_index

EQUITY_TYPES = frozenset({"指数型-股票", "指数型-海外股票"})
GOLD_TYPE = "指数型-其他"
BUCKETS = ("equity", "gold", "defensive")
BUCKET_LABELS = {
    "equity": "偏股指数基金",
    "gold": "黄金 ETF",
    "defensive": "债券/红利",
}
CATEGORY_LABELS = {
    "equity": "偏股",
    "gold": "黄金",
    "bond": "债券",
    "dividend": "红利",
}
DEFAULT_WEIGHTS_PCT = {"equity": "40", "gold": "10", "defensive": "50"}
WATCH_CATEGORIES = {
    "equity": "偏股指数基金",
    "gold": "黄金 ETF",
    "dividend": "红利",
    "bond": "债券",
}

# 用户指定的 5 个红利指数；include / exclude / extra_codes 与估值页的名称匹配逻辑一致。
DIVIDEND_INDICES = [
    {"code": "SH000015", "name": "上证红利", "include": ["上证红利"],
     "exclude": ["低波"], "extra_codes": ["510880"]},
    {"code": "SH000922", "name": "中证红利", "include": ["中证红利", "红利ETF"],
     "exclude": ["红利ETF华泰柏瑞", "低波", "成长", "300红利", "深证红利", "上证红利",
                 "标普", "港股", "恒生", "国企", "央企", "质量", "价值", "潜力",
                 "100", "50"]},
    {"code": "SH000825", "name": "央企红利", "include": ["央企红利"],
     "exclude": ["港股", "恒生", "低波"]},
    {"code": "SH000821", "name": "沪深300红利", "include": ["沪深300红利"],
     "exclude": ["低波"]},
    {"code": "CSIH30269", "name": "红利低波", "include": ["红利低波"],
     "exclude": ["100", "50", "300", "港股", "恒生"]},
]


@dataclass(frozen=True)
class FundInfo:
    code: str
    name: str
    type: str = ""
    venue: str = "etf"    # etf / otc
    price: float | None = None
    price_date: str | None = None


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def build_catalog(etf_rows, fund_rows, fund_types) -> dict[str, FundInfo]:
    """把新浪 ETF 列表 + 天天基金净值/类型拼成 code -> FundInfo 目录。

    同码优先场内（新浪 ETF）；其余为场外。
    """
    types = {str(k): str(v or "") for k, v in (fund_types or {}).items()}
    catalog: dict[str, FundInfo] = {}
    for row in (etf_rows or []):
        code = str(row.get("code") or "").strip()
        name = str(row.get("name") or "").strip()
        if code and name:
            catalog[code] = FundInfo(
                code=code, name=name, type=types.get(code, ""), venue="etf",
                price=_num(row.get("price")), price_date=row.get("date"))
    for row in (fund_rows or []):
        code = str(row.get("code") or "").strip()
        name = str(row.get("name") or "").strip()
        if code and name and code not in catalog:
            catalog[code] = FundInfo(
                code=code, name=name, type=types.get(code, ""), venue="otc",
                price=_num(row.get("nav")), price_date=row.get("date"))
    return catalog


def match_dividend(code: str, name: str) -> str | None:
    """名称（或 extra_codes）匹配 5 个红利指数之一 → 返回指数代码。"""
    for idx in DIVIDEND_INDICES:
        if str(code) in {str(c) for c in (idx.get("extra_codes") or [])}:
            return idx["code"]
    return match_index(name, DIVIDEND_INDICES)


def classify_fund(info: FundInfo) -> dict:
    """返回该基金可属于哪些分类；同一只基金可能同时是偏股与红利。"""
    ft = info.type or ""
    nm = info.name or ""
    return {
        "equity": (ft in EQUITY_TYPES) and ("增强" not in nm),
        "gold": (ft == GOLD_TYPE) and ("黄金" in nm),
        "bond": ("债券" in ft) or ("固收" in ft),
        "dividend": match_dividend(info.code, nm) is not None,
    }


def bucket_accepts(bucket: str, flags: dict) -> bool:
    if bucket == "equity":
        return bool(flags.get("equity"))
    if bucket == "gold":
        return bool(flags.get("gold"))
    if bucket == "defensive":
        return bool(flags.get("bond")) or bool(flags.get("dividend"))
    return False


def validate_watch(code: str, category: str, catalog) -> tuple[dict | None, str | None]:
    """校验「自选」基金是否符合所选分类（仅参考用途，不影响计划）。"""
    if category not in WATCH_CATEGORIES:
        return None, "自选分类非法"
    info = (catalog or {}).get(code)
    if info is None:
        return None, f"代码 {code} 不存在于基金池（场内 ETF / 场外基金）"
    flags = classify_fund(info)
    ok = {"equity": flags["equity"], "gold": flags["gold"],
          "dividend": flags["dividend"], "bond": flags["bond"]}[category]
    if not ok:
        return None, f"{code}（{info.name}）不符合「{WATCH_CATEGORIES[category]}」分类"
    return {"code": code, "name": info.name, "category": category}, None


def match_index_for_fund(code: str, name: str, indices_cfg) -> str | None:
    """基金 → 估值指数（先查配置的 extra_codes，再按名称匹配）。"""
    for idx in (indices_cfg or []):
        if str(code) in {str(c) for c in (idx.get("extra_codes") or [])}:
            return idx["code"]
    return match_index(name, indices_cfg or [])


def parse_codes(text: str) -> list[str]:
    """按空白 / 逗号 / 顿号 / 分号切分基金代码。"""
    parts = re.split(r"[\s,，、;；]+", (text or "").strip())
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if p:
            out.append(p)
    return out


def validate_selection(codes_by_bucket: dict, catalog: dict, indices_cfg):
    """校验三个桶的选基。

    返回 (funds, errors)。funds 每项：symbol / name / bucket / category / index_code / venue。
    """
    errors: list[str] = []
    funds: list[dict] = []
    seen: set[str] = set()
    for bucket in BUCKETS:
        label = BUCKET_LABELS[bucket]
        codes = codes_by_bucket.get(bucket) or []
        if not codes:
            errors.append(f"{label}：至少选一只基金")
            continue
        for code in codes:
            if code in seen:
                errors.append(f"代码 {code} 重复出现")
                continue
            seen.add(code)
            info = catalog.get(code)
            if info is None:
                errors.append(f"代码 {code} 不在基金池（场内 ETF / 场外基金）")
                continue
            flags = classify_fund(info)
            if not bucket_accepts(bucket, flags):
                errors.append(f"{code}（{info.name}）不符合「{label}」的分类要求")
                continue
            index_code = None
            if bucket == "equity":
                index_code = match_index_for_fund(code, info.name, indices_cfg)
                if not index_code:
                    errors.append(
                        f"{code}（{info.name}）无法匹配到宽基估值指数，不能作为偏股基金使用")
                    continue
                category = "equity"
            elif bucket == "gold":
                category = "gold"
            else:
                category = "dividend" if flags["dividend"] else "bond"
            funds.append(dict(
                symbol=code, name=info.name, bucket=bucket, category=category,
                index_code=index_code, venue=info.venue))
    return funds, errors


def parse_weights_pct(weights_pct: dict) -> tuple[dict, list[str]]:
    """把界面输入的百分比权重（如 40 / 10 / 50）转成小数；合计必须 = 100%。"""
    errors: list[str] = []
    out: dict[str, float] = {}
    for bucket in BUCKETS:
        label = BUCKET_LABELS[bucket]
        raw = weights_pct.get(bucket, "")
        try:
            v = float(str(raw).strip().rstrip("%"))
        except (TypeError, ValueError):
            errors.append(f"桶权重（{label}）必须是数字")
            continue
        if v <= 0 or v > 100:
            errors.append(f"桶权重（{label}）必须在 0 到 100 之间")
            continue
        out[bucket] = v / 100.0
    if not errors and abs(sum(out.values()) - 1.0) > 1e-6:
        errors.append("桶权重合计必须 = 100%")
    return out, errors


def parse_positive(raw, label: str) -> tuple[float | None, str | None]:
    try:
        v = float(str(raw).strip())
    except (TypeError, ValueError):
        return None, f"{label}必须是数字"
    if v <= 0:
        return None, f"{label}必须大于 0"
    return v, None


def plan_summary(funds: list[dict], weights: dict, total: float, monthly: float) -> list[dict]:
    """给每只基金补上计划内权重、目标金额、初始买入与周定投金额（纯计算）。"""
    counts = {b: sum(1 for f in funds if f["bucket"] == b) for b in BUCKETS}
    rows: list[dict] = []
    for f in funds:
        bucket = f["bucket"]
        n = counts.get(bucket) or 1
        w = weights[bucket] / n
        target = w * total
        if bucket == "equity":
            initial = target / 10.0
            weekly = monthly / 4.0 / n
        else:
            initial = target
            weekly = None
        rows.append(dict(f, weight=w, target=target, initial=initial, weekly=weekly))
    return rows
