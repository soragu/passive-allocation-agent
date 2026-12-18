"""宽基估值页的纯逻辑：判定、分类、名称匹配、视图组装。

不触网、不碰数据库；I/O 在 datasource 与 webapp 里。
"""
from __future__ import annotations

import re

LOW = 0.30
HIGH = 0.70
DIVERGE = 0.30
EXTREME_LOW = 0.10
EXTREME_HIGH = 0.90
EPS = 1e-9

# 天天基金「指数型-*」→ 页面分类
FUND_CATEGORIES = {
    "指数型-股票": "股票型",
    "指数型-海外股票": "海外股票型",
    "指数型-固收": "债券型",
    "指数型-其他": "其他",
}
INDEX_FUND_TYPES = frozenset(FUND_CATEGORIES)
SHARE_CLASS_RE = re.compile(r"([A-Z])$")
LEADING_MARK_RE = re.compile(r"^(XD|XR|DR)", re.I)

# 名称里出现这些词说明是「同指数下的风格/行业变体」，不是宽基本身；
# 匹配时先把命中的指数关键词从名称里去掉，再看剩余部分是否含这些词。
STYLE_WORDS = (
    "红利", "价值", "成长", "低波", "等权", "ESG", "指增", "增强", "现金流",
    "质量", "动量", "低风险", "医药", "医疗", "消费", "金融", "地产", "银行",
    "证券", "保险", "能源", "资源", "有色", "钢铁", "煤炭", "电力", "基建",
    "汽车", "家电", "食品", "饮料", "农业", "旅游", "科技", "信息", "电信",
    "通信", "计算机", "传媒", "军工", "环保", "新能源", "碳中和", "机器人",
    "人工智能", "芯片", "半导体", "生物", "创新药", "黄金", "商品", "油气",
    "原油", "AI", "800", "A50",
)


def clean_name(name: str) -> str:
    """行情简称可能带 XD/XR/DR 前缀（除权除息标记），匹配前去掉。"""
    return LEADING_MARK_RE.sub("", name or "")


def _float(v):
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def classify(pe_pct, pb_pct, low: float = LOW, high: float = HIGH) -> dict:
    """综合分位 = PE 与 PB 分位的平均（只一侧有效用一侧）。返回 label/score/flags。"""
    pe_pct = _float(pe_pct)
    pb_pct = _float(pb_pct)
    valid = [v for v in (pe_pct, pb_pct) if v is not None]
    if not valid:
        return dict(label="数据不足", score=None, flags=["数据不足"])
    score = sum(valid) / len(valid)
    flags: list[str] = []
    if pe_pct is None:
        flags.append("仅 PB")
    elif pb_pct is None:
        flags.append("仅 PE")
    if pe_pct is not None and pb_pct is not None and abs(pe_pct - pb_pct) >= DIVERGE - EPS:
        flags.append("PE/PB 分化")
    if score <= EXTREME_LOW + EPS:
        flags.append("极低")
    if score >= EXTREME_HIGH - EPS:
        flags.append("极高")
    if score <= low + EPS:
        label = "低估"
    elif score >= high - EPS:
        label = "高估"
    else:
        label = "适中"
    return dict(label=label, score=score, flags=flags)


def fund_category(fund_type: str | None) -> str | None:
    return FUND_CATEGORIES.get(fund_type or "")


def share_class(name: str) -> str:
    n = (name or "").strip()
    n = re.sub(r"\((LOF|QDII)\)$", "", n).strip()
    m = SHARE_CLASS_RE.search(n)
    return m.group(1) if m else "其他"


def is_enhanced(name: str) -> bool:
    return "增强" in (name or "")


def is_linked(name: str) -> bool:
    return "联接" in (name or "")


def match_index(name: str, indices: list[dict]) -> str | None:
    """按关键词把基金名匹配到指数；最长关键词优先，exclude 命中即跳过。

    命中关键词后，剩余名称若含风格/行业词（STYLE_WORDS）则视为变体，不算宽基本身。
    """
    name = clean_name(name)
    best_len = -1
    best_code = None
    for idx in indices:
        exc = idx.get("exclude") or []
        if any(e and e in name for e in exc):
            continue
        for kw in (idx.get("include") or []):
            if not kw or kw not in name or len(kw) <= best_len:
                continue
            rest = name.replace(kw, "", 1)
            if any(w in rest for w in STYLE_WORDS):
                continue
            best_len = len(kw)
            best_code = idx["code"]
    return best_code


def _size_billion(row) -> float | None:
    v = _float(row.get("mktcap"))
    return v / 10000.0 if v else None


def build_view(*, indices_cfg, valuation_rows, etf_rows, fund_rows, fund_types,
               target_symbols=frozenset(), holding_symbols=frozenset(),
               thresholds=None) -> dict:
    """把各数据源的原始行组装成页面视图模型。"""
    low = (thresholds or {}).get("low", LOW)
    high = (thresholds or {}).get("high", HIGH)

    val_map = {r["code"]: r for r in (valuation_rows or []) if r.get("code")}
    cfg_codes = [i["code"] for i in indices_cfg]
    extra = {}
    for cfg in indices_cfg:
        for c in (cfg.get("extra_codes") or []):
            extra[str(c)] = cfg["code"]

    etf_by = {c: [] for c in cfg_codes}
    for row in (etf_rows or []):
        name = str(row.get("name") or "")
        code = str(row.get("code") or "")
        if not name or not code or is_enhanced(name):
            continue
        idx_code = extra.get(code) or match_index(name, indices_cfg)
        if idx_code is None:
            continue
        etf_by.setdefault(idx_code, []).append(dict(
            code=code, name=name, price=_float(row.get("price")),
            size=_size_billion(row),
            category=fund_category(fund_types.get(code)) or "其他",
            share_class=share_class(name), linked=is_linked(name),
            in_target=code in target_symbols, in_holdings=code in holding_symbols,
        ))

    fund_by = {c: [] for c in cfg_codes}
    for row in (fund_rows or []):
        name = str(row.get("name") or "")
        code = str(row.get("code") or "")
        if not name or not code or is_enhanced(name):
            continue
        cat = fund_category(fund_types.get(code))
        if cat is None:                    # 不是指数型基金
            continue
        idx_code = extra.get(code) or match_index(name, indices_cfg)
        if idx_code is None:
            continue
        fund_by.setdefault(idx_code, []).append(dict(
            code=code, name=name, price=_float(row.get("nav")),
            date=row.get("date"), size=None, category=cat,
            share_class=share_class(name), linked=is_linked(name),
            in_target=code in target_symbols, in_holdings=code in holding_symbols,
        ))

    groups: list[dict] = []
    group_map: dict[str, dict] = {}
    for order, cfg in enumerate(indices_cfg):
        val = val_map.get(cfg["code"], {})
        pe = _float(val.get("pe"))
        pb = _float(val.get("pb"))
        pe_pct = _float(val.get("pe_pct"))
        pb_pct = _float(val.get("pb_pct"))
        if val:
            c = classify(pe_pct, pb_pct, low, high)
        else:
            c = dict(label="暂无估值", score=None, flags=["暂无估值"])
        idx = dict(
            code=cfg["code"], name=cfg.get("name") or val.get("name") or cfg["code"],
            group=cfg.get("group") or "其他", order=order,
            pe=pe, pb=pb, pe_pct=pe_pct, pb_pct=pb_pct,
            score=c["score"], label=c["label"], flags=c["flags"],
            dividend=_float(val.get("yeild")),
            begin=val.get("begin"), data_date=val.get("data_date"),
            has_valuation=bool(val),
            etfs=sorted(etf_by.get(cfg["code"], []), key=lambda r: r["code"]),
            funds=sorted(fund_by.get(cfg["code"], []), key=lambda r: r["code"]),
        )
        if idx["group"] not in group_map:
            group_map[idx["group"]] = dict(name=idx["group"], indices=[])
            groups.append(group_map[idx["group"]])
        group_map[idx["group"]]["indices"].append(idx)

    dates = [r.get("data_date") for r in (valuation_rows or []) if r.get("data_date")]
    return dict(groups=groups, data_date=max(dates) if dates else None,
                thresholds=dict(low=low, high=high), errors=[])
