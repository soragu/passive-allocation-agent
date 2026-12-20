"""宽基估值页的纯函数与路由测试（假数据，不触网、不碰库）。

运行：python tests/test_valuation.py
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from datasource.funds import parse_fund_nav, parse_fund_types
from datasource.valuation import parse_index_eva
from valuation import (build_view, classify, is_enhanced, is_linked, match_index,
                       share_class)
from webapp.app import create_app


# ------------------------------------------------------------------ classify
def test_classify_boundaries():
    assert classify(0.30, 0.30)["label"] == "低估"
    assert classify(0.70, 0.70)["label"] == "高估"
    assert classify(0.31, 0.31)["label"] == "适中"
    assert classify(0.29, 0.29)["label"] == "低估"


def test_classify_missing_and_flags():
    r = classify(None, 0.4)
    assert r["label"] == "适中" and r["flags"] == ["仅 PB"]
    r2 = classify(0.2, None)
    assert r2["flags"] == ["仅 PE"]
    r3 = classify(None, None)
    assert r3["label"] == "数据不足" and r3["score"] is None
    r4 = classify(0.90, 0.10)
    assert "PE/PB 分化" in r4["flags"]
    assert "极低" in classify(0.05, 0.05)["flags"]
    assert "极高" in classify(0.95, 0.95)["flags"]


# ------------------------------------------------------------------ helpers
def test_share_class():
    assert share_class("华夏沪深300ETF联接A") == "A"
    assert share_class("华夏沪深300ETF联接C") == "C"
    assert share_class("华宝标普中国A股红利机会ETF联接A(LOF)") == "A"
    assert share_class("广发纳指100ETF联接人民币(QDII)A") == "A"
    assert share_class("某指数基金") == "其他"


def test_is_enhanced_and_linked():
    assert is_enhanced("富国中证红利指数增强A")
    assert not is_enhanced("华夏沪深300ETF联接A")
    assert is_linked("华夏沪深300ETF联接A")
    assert not is_linked("华夏沪深300ETF")


CFG = [
    {"code": "SH000300", "name": "沪深300", "group": "A 股主要宽基",
     "include": ["沪深300"]},
    {"code": "HKHSTECH", "name": "恒生科技", "group": "跨境",
     "include": ["恒生科技"]},
    {"code": "SH000403", "name": "中证100", "group": "A 股主要宽基",
     "include": ["中证100"], "exclude": ["中证1000"]},
    {"code": "SH000852", "name": "中证1000", "group": "A 股主要宽基",
     "include": ["中证1000"]},
    {"code": "SH000015", "name": "上证红利", "group": "红利",
     "include": ["上证红利"], "extra_codes": ["510880"]},
]


def test_match_index_longest_and_exclude():
    assert match_index("中证1000ETF南方", CFG) == "SH000852"
    assert match_index("中证100ETF", CFG) == "SH000403"
    assert match_index("恒生科技ETF华夏", CFG) == "HKHSTECH"
    assert match_index("恒生ETF易方达", CFG) is None
    assert match_index("随机基金", CFG) is None


def test_match_index_rejects_style_variants():
    # 命中指数关键词后，剩余名称里含风格/行业词 → 不算宽基本身
    assert match_index("沪深300红利ETF", CFG) is None
    assert match_index("沪深300ESGETF", CFG) is None
    assert match_index("中证1000成长ETF", CFG) is None
    # XD/XR 前缀不影响匹配
    assert match_index("XD恒生科技ETF", CFG) == "HKHSTECH"


# ------------------------------------------------------------------ parsers
def test_parse_index_eva():
    payload = {"data": {"items": [
        {"index_code": "SH000300", "name": "沪深300", "pe": 13.146, "pb": 1.3638,
         "pe_percentile": 0.58, "pb_percentile": 0.2848, "yeild": 0.0283,
         "begin_at": 1472659200000, "ts": 1797436800000, "eva_type": "mid"},
    ]}}
    rows = parse_index_eva(payload)
    assert len(rows) == 1
    r = rows[0]
    assert r["code"] == "SH000300"
    assert r["pe_pct"] == 0.58 and r["pb_pct"] == 0.2848
    assert r["begin"] == "2016-09-01"
    assert r["data_date"] == "2026-12-17"


def test_parse_fund_nav():
    text = ('var db={showday:["2026-12-17","2026-12-16"],datas:['
            '["000051","华夏300联接A","PY", "1.42","2.00","1.40","2.00","0.02"],'
            '["050025","博时标普500ETF联接A","PY","","","5.063","5.122",""]'
            '],chars:[]}')
    rows = parse_fund_nav(text)
    by = {r["code"]: r for r in rows}
    assert by["000051"]["nav"] == 1.42 and by["000051"]["date"] == "2026-12-17"
    assert by["050025"]["nav"] == 5.063 and by["050025"]["date"] == "2026-12-16"


def test_parse_fund_types():
    text = 'var r = [["000051","PY","华夏沪深300ETF联接A","指数型-股票","PY"],' \
           '["007721","PY","天弘标普500发起(QDII-FOF)A","QDII-FOF","PY"]]'
    types = parse_fund_types(text)
    assert types["000051"] == "指数型-股票"
    assert types["007721"] == "QDII-FOF"


# ------------------------------------------------------------------ build_view
def test_build_view():
    valuation_rows = [
        dict(code="SH000300", pe=13.1, pb=1.36, pe_pct=0.58, pb_pct=0.28,
             yeild=0.028, begin="2016-09-01", data_date="2026-12-17"),
        dict(code="HKHSTECH", pe=30.0, pb=4.0, pe_pct=0.03, pb_pct=0.03,
             yeild=0.0, begin="2020-01-01", data_date="2026-12-17"),
    ]
    etf_rows = [
        dict(code="510300", name="沪深300ETF华泰柏瑞", price=4.074, mktcap=9826320.0),
        dict(code="510880", name="红利ETF华泰柏瑞", price=3.442, mktcap=1927752.0),
        dict(code="513180", name="恒生科技ETF华夏", price=0.446, mktcap=10000.0),
        dict(code="588000", name="科创50ETF华夏", price=1.426, mktcap=100.0),
        dict(code="512100", name="中证1000增强ETF", price=2.0, mktcap=100.0),
    ]
    fund_rows = [
        dict(code="000051", name="华夏沪深300ETF联接A", nav=1.42, date="2026-12-17"),
        dict(code="000052", name="华夏沪深300ETF联接C", nav=1.40, date="2026-12-17"),
        dict(code="007721", name="天弘标普500发起(QDII-FOF)A", nav=1.1, date="2026-12-17"),
        dict(code="013293", name="西部利得恒生科技指数(QDII)A", nav=0.98, date="2026-12-17"),
        dict(code="100032", name="富国中证红利指数增强A", nav=1.3, date="2026-12-17"),
    ]
    fund_types = {
        "510300": "指数型-股票", "510880": "指数型-股票", "513180": "指数型-海外股票",
        "588000": "指数型-股票", "512100": "指数型-股票",
        "000051": "指数型-股票", "000052": "指数型-股票",
        "007721": "QDII-FOF", "013293": "指数型-海外股票", "100032": "指数型-股票",
    }
    view = build_view(indices_cfg=CFG, valuation_rows=valuation_rows,
                      etf_rows=etf_rows, fund_rows=fund_rows,
                      fund_types=fund_types,
                      target_symbols={"510300"}, holding_symbols={"510300"})
    groups = [g["name"] for g in view["groups"]]
    assert groups == ["A 股主要宽基", "跨境", "红利"]

    by = {i["code"]: i for g in view["groups"] for i in g["indices"]}
    hs = by["SH000300"]
    assert hs["pe"] == 13.1
    assert hs["score"] is not None and abs(hs["score"] - 0.43) < 1e-9
    assert hs["label"] == "适中"
    assert "PE/PB 分化" in hs["flags"]
    assert [e["code"] for e in hs["etfs"]] == ["510300"]
    assert [f["code"] for f in hs["funds"]] == ["000051", "000052"]
    assert hs["etfs"][0]["size"] == 982.632
    assert hs["etfs"][0]["category"] == "股票型"
    assert hs["etfs"][0]["in_target"] is True and hs["etfs"][0]["in_holdings"] is True
    assert hs["funds"][0]["share_class"] == "A" and hs["funds"][1]["share_class"] == "C"
    assert hs["funds"][0]["linked"] is True

    hk = by["HKHSTECH"]
    assert hk["label"] == "低估"
    assert [e["code"] for e in hk["etfs"]] == ["513180"]
    assert [f["code"] for f in hk["funds"]] == ["013293"]
    assert hk["funds"][0]["category"] == "海外股票型"

    hl = by["SH000015"]
    assert hl["label"] == "暂无估值" and hl["has_valuation"] is False
    assert [e["code"] for e in hl["etfs"]] == ["510880"]

    all_codes = {f["code"] for g in view["groups"] for i in g["indices"]
                 for f in i["funds"]}
    assert "007721" not in all_codes        # QDII-FOF 不是指数型
    assert "100032" not in all_codes        # 增强剔除
    all_etf = {e["code"] for g in view["groups"] for i in g["indices"]
               for e in i["etfs"]}
    assert "512100" not in all_etf          # 增强 ETF 剔除
    assert "588000" not in all_etf          # 不在配置范围


def test_gold_group_matching_and_missing_valuation():
    cfg = [{"code": "GOLD", "name": "黄金（上海金 / Au99.99）", "group": "黄金",
            "include": ["上海金", "黄金"],
            "exclude": ["股票", "黄金股", "产业", "矿业", "有色", "资源", "稀有",
                        "金融", "金科", "现金", "主题", "全球", "国际", "QDII",
                        "LOF", "天天金"],
            "extra_codes": ["518600", "518680", "159834"]}]
    etf_rows = [
        dict(code="518880", name="黄金ETF华安", price=7.523, mktcap=100.0),
        dict(code="518600", name="金ETF广发", price=7.838, mktcap=100.0),
        dict(code="159834", name="金ETF", price=7.87, mktcap=100.0),
        dict(code="518860", name="上海金ETF建信", price=7.537, mktcap=100.0),
        dict(code="517400", name="黄金股ETF国泰", price=1.289, mktcap=100.0),
        dict(code="159321", name="黄金产业", price=1.249, mktcap=100.0),
        dict(code="511670", name="华泰天天金ETF", price=100.0, mktcap=100.0),
    ]
    fund_rows = [
        dict(code="000216", name="华安黄金ETF联接A", nav=2.7383, date="2026-12-18"),
        dict(code="000218", name="国泰黄金ETF联接A", nav=2.8558, date="2026-12-18"),
        dict(code="008986", name="广发上海金ETF联接A", nav=1.2, date="2026-12-18"),
        dict(code="021673", name="国泰黄金股ETF联接A", nav=1.2022, date="2026-12-18"),
        dict(code="021074", name="华夏中证沪深港黄金产业股票ETF发起式联接A",
             nav=1.215, date="2026-12-18"),
    ]
    fund_types = {
        "518880": "指数型-其他", "518600": "指数型-其他", "159834": "指数型-其他",
        "518860": "指数型-其他", "517400": "指数型-股票", "159321": "指数型-股票",
        "511670": "货币型-普通货币",
        "000216": "指数型-其他", "000218": "指数型-其他", "008986": "指数型-其他",
        "021673": "指数型-股票", "021074": "指数型-股票",
    }
    view = build_view(indices_cfg=cfg, valuation_rows=[], etf_rows=etf_rows,
                      fund_rows=fund_rows, fund_types=fund_types)
    assert [g["name"] for g in view["groups"]] == ["黄金"]
    idx = view["groups"][0]["indices"][0]
    assert idx["label"] == "暂无估值" and idx["score"] is None
    names = {e["name"] for e in idx["etfs"]}
    assert [e["code"] for e in idx["etfs"]] == ["159834", "518600", "518860", "518880"]
    assert [f["code"] for f in idx["funds"]] == ["000216", "000218", "008986"]
    assert "黄金股ETF国泰" not in names and "黄金产业" not in names
    assert "华泰天天金ETF" not in names


# ------------------------------------------------------------------ routes
class FakeRepo:
    def holding_symbols(self):
        return {"510300"}

    def plan_fund_symbols(self):
        return {"510300"}

    def latest_plan(self):
        return None

    def watchlist(self):
        return []


def _fake_view():
    return dict(
        data_date="2026-12-17", errors=[],
        groups=[dict(name="A 股主要宽基", indices=[dict(
            code="SH000300", name="沪深300", group="A 股主要宽基", order=0,
            pe=13.1, pb=1.36, pe_pct=0.58, pb_pct=0.28, score=0.43,
            label="适中", flags=["PE/PB 分化"], dividend=0.028,
            begin="2016-09-01", data_date="2026-12-17",
            etfs=[dict(code="510300", name="沪深300ETF华泰柏瑞", price=4.07,
                       size=982.6, category="股票型", share_class="其他",
                       linked=False, in_target=True, in_holdings=True)],
            funds=[dict(code="000051", name="华夏沪深300ETF联接A", price=1.42,
                        date="2026-12-17", category="股票型", share_class="A",
                        linked=True, in_target=False, in_holdings=False)],
        )])])


def test_valuation_route():
    app = create_app(FakeRepo(), valuation_provider=_fake_view)
    client = app.test_client()
    r = client.get("/valuation")
    assert r.status_code == 200
    text = r.get_data(as_text=True)
    assert "宽基估值" in text
    assert "510300" in text and "000051" in text
    assert "PE/PB 分化" in text
    assert 'id="veh-q"' in text and 'id="f-place"' in text
    assert 'href="/"' in text


def test_valuation_route_handles_provider_failure():
    def boom():
        raise RuntimeError("boom")

    app = create_app(FakeRepo(), valuation_provider=boom)
    r = app.test_client().get("/valuation")
    assert r.status_code == 200
    assert "页面数据加载失败" in r.get_data(as_text=True)


def test_index_page_links_to_valuation():
    app = create_app(FakeRepo(), valuation_provider=_fake_view)
    r = app.test_client().get("/")
    assert r.status_code == 200
    assert "/valuation" in r.get_data(as_text=True)


if __name__ == "__main__":
    fns = [f for f in sorted(dir()) if f.startswith("test_")]
    ok = fail = 0
    for f in fns:
        try:
            globals()[f]()
            print(f"PASS {f}")
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {f} -> {type(e).__name__}: {e}")
            fail += 1
    print(f"{ok} passed, {fail} failed")
    raise SystemExit(1 if fail else 0)
