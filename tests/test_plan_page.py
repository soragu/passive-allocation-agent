"""#11 计划页与定投计划向导：基金池分类/选基/页面流程测试。

不触网、不碰真实库：基金池用假目录，仓储用 FakeRepo。
运行：python tests/test_plan_page.py
"""
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fundpool import (FundInfo, build_catalog, classify_fund, match_dividend,  # noqa: E402
                      parse_codes, parse_positive, parse_weights_pct, plan_summary,
                      validate_selection)
from webapp.app import create_app  # noqa: E402


CATALOG = {
    "510300": FundInfo("510300", "沪深300ETF华泰柏瑞", "指数型-股票", "etf", 4.0),
    "510500": FundInfo("510500", "中证500ETF", "指数型-股票", "etf"),
    "518880": FundInfo("518880", "黄金ETF华安", "指数型-其他", "etf", 7.5),
    "159937": FundInfo("159937", "黄金9999", "指数型-其他", "etf"),
    "510880": FundInfo("510880", "红利ETF华泰柏瑞", "指数型-股票", "etf", 3.4),
    "511010": FundInfo("511010", "国债ETF", "指数型-固收", "etf"),
    "000999": FundInfo("000999", "易方达纯债债券A", "债券型-长债", "otc"),
    "512100": FundInfo("512100", "中证1000增强ETF", "指数型-股票", "etf"),
    "513180": FundInfo("513180", "恒生科技ETF华夏", "指数型-海外股票", "etf"),
    "007721": FundInfo("007721", "天弘标普500发起(QDII-FOF)A", "QDII-FOF", "otc"),
    "159999": FundInfo("159999", "港股通央企红利ETF华夏", "指数型-股票", "etf"),
    "999999": FundInfo("999999", "某冷门指数ETF", "指数型-股票", "etf"),
}

IDX_CFG = [
    {"code": "SH000300", "include": ["沪深300"]},
    {"code": "SH000905", "include": ["中证500"]},
    {"code": "HKHSTECH", "include": ["恒生科技"]},
    {"code": "SH000015", "include": ["上证红利"], "extra_codes": ["510880"]},
    {"code": "SH000922", "include": ["中证红利"]},
    {"code": "SH000825", "include": ["央企红利"], "exclude": ["港股"]},
    {"code": "SH000821", "include": ["沪深300红利"]},
    {"code": "CSIH30269", "include": ["红利低波"], "exclude": ["100", "50", "300", "港股", "恒生"]},
]

VALID_STATE = {
    "codes": {"equity": ["510300"], "gold": ["518880"], "defensive": ["510880"]},
    "monthly": "2000",
    "weights": {"equity": "40", "gold": "10", "defensive": "50"},
}
VALID_STATE_JSON = json.dumps(VALID_STATE, ensure_ascii=False)


# ------------------------------------------------------------------ pure logic
def test_classify_flags():
    f = lambda c: classify_fund(CATALOG[c])  # noqa: E731
    assert f("510300")["equity"] and not f("510300")["gold"]
    assert f("512100")["equity"] is False          # 增强
    assert f("007721")["equity"] is False          # QDII-FOF
    assert f("513180")["equity"] is True
    assert f("518880")["gold"] and f("159937")["gold"]
    assert f("511010")["bond"] and f("000999")["bond"]
    assert f("510880")["dividend"] and f("510880")["equity"]
    assert f("159999")["dividend"] is False        # 港股通央企红利不算


def test_match_dividend():
    assert match_dividend("510880", "红利ETF华泰柏瑞") == "SH000015"
    assert match_dividend("0", "中证红利ETF招商") == "SH000922"
    assert match_dividend("0", "红利低波ETF华泰柏瑞") == "CSIH30269"
    assert match_dividend("0", "红利低波100ETF景顺") is None
    assert match_dividend("0", "港股通央企红利ETF华夏") is None
    assert match_dividend("0", "沪深300红利ETF建信") == "SH000821"


def test_build_catalog_etf_preferred():
    cat = build_catalog(
        [{"code": "510300", "name": "沪深300ETF华泰柏瑞"}],
        [{"code": "510300", "name": "重复的场外名字"}, {"code": "000051", "name": "华夏沪深300ETF联接A"}],
        {"510300": "指数型-股票", "000051": "指数型-股票"})
    assert cat["510300"].venue == "etf" and cat["510300"].name == "沪深300ETF华泰柏瑞"
    assert cat["000051"].venue == "otc" and cat["000051"].type == "指数型-股票"


def test_parse_codes_and_weights():
    assert parse_codes("510300,\n510500；518880 510880") == ["510300", "510500", "518880", "510880"]
    w, errs = parse_weights_pct({"equity": "40", "gold": "10", "defensive": "50"})
    assert not errs and abs(w["equity"] - 0.4) < 1e-12 and abs(w["defensive"] - 0.5) < 1e-12
    _, errs = parse_weights_pct({"equity": "40", "gold": "10", "defensive": "40"})
    assert any("合计" in e for e in errs)
    _, errs = parse_weights_pct({"equity": "0", "gold": "10", "defensive": "90"})
    assert any("0 到 100" in e for e in errs)
    assert parse_positive("100000", "计划总资金") == (100000.0, None)
    assert parse_positive("abc", "计划总资金")[1] is not None
    assert parse_positive("0", "计划总资金")[1] is not None


def test_validate_selection_ok():
    funds, errors = validate_selection(
        {"equity": ["510300"], "gold": ["518880"], "defensive": ["510880"]},
        CATALOG, IDX_CFG)
    assert not errors
    by = {f["symbol"]: f for f in funds}
    assert by["510300"]["index_code"] == "SH000300"
    assert by["510300"]["category"] == "equity"
    assert by["518880"]["category"] == "gold"
    assert by["510880"]["category"] == "dividend"
    assert by["510300"]["venue"] == "etf"


def test_validate_selection_errors():
    base = {"equity": ["510300"], "gold": ["518880"], "defensive": ["510880"]}
    _, errs = validate_selection({**base, "equity": ["000000"]}, CATALOG, IDX_CFG)
    assert any("不在基金池" in e for e in errs)

    _, errs = validate_selection({**base, "equity": ["518880"]}, CATALOG, IDX_CFG)
    assert any("不符合" in e for e in errs)

    _, errs = validate_selection({**base, "defensive": ["510300"]}, CATALOG, IDX_CFG)
    assert any("重复" in e for e in errs)

    _, errs = validate_selection({**base, "equity": ["999999"]}, CATALOG, IDX_CFG)
    assert any("无法匹配" in e for e in errs)

    _, errs = validate_selection({**base, "defensive": []}, CATALOG, IDX_CFG)
    assert any("至少选一只" in e for e in errs)


def test_plan_summary_amounts():
    funds, _ = validate_selection(
        {"equity": ["510300", "510500"], "gold": ["518880"], "defensive": ["510880"]},
        CATALOG, IDX_CFG)
    rows = plan_summary(funds, {"equity": 0.4, "gold": 0.1, "defensive": 0.5},
                        total=100000, monthly=2000)
    by = {r["symbol"]: r for r in rows}
    assert abs(by["510300"]["weight"] - 0.2) < 1e-12
    assert abs(by["510300"]["initial"] - 2000) < 1e-9     # 40%/2/10
    assert abs(by["510300"]["weekly"] - 250) < 1e-9       # 2000/4/2
    assert abs(by["518880"]["initial"] - 10000) < 1e-9    # 10% 买满
    assert by["518880"]["weekly"] is None
    assert abs(by["510880"]["initial"] - 50000) < 1e-9    # 50% 买满


# ------------------------------------------------------------------ web flow
class FakeRepo:
    def __init__(self):
        self.plan = None
        self.funds = []
        self.created = None

    def latest_plan(self):
        return self.plan

    def plan_funds(self, plan_id):
        return self.funds

    def trades(self, plan_id):
        return []

    def active_rounds(self, plan_id):
        return []

    def round_levels(self, plan_id):
        return []

    def create_plan(self, **kw):
        self.created = kw
        self.plan = dict(
            plan_id=1, status="active", total_capital=kw["total_capital"],
            monthly_amount=kw["monthly_amount"], start_pct=kw["start_pct"],
            high_pct=kw["high_pct"],
            equity_weight=kw["weights"]["equity"],
            gold_weight=kw["weights"]["gold"],
            defensive_weight=kw["weights"]["defensive"])
        counts = {"equity": 0, "gold": 0, "defensive": 0}
        for f in kw["funds"]:
            counts[f["bucket"]] += 1
        self.funds = [dict(f, weight=kw["weights"][f["bucket"]] / counts[f["bucket"]])
                      for f in kw["funds"]]
        return 1


def _fake_view():
    return {"data_date": None, "groups": [], "errors": []}


def _client(repo=None):
    repo = repo or FakeRepo()
    app = create_app(repo, valuation_provider=_fake_view,
                     catalog_provider=lambda: CATALOG)
    return app.test_client(), repo


def _state_from(resp) -> str:
    text = resp.get_data(as_text=True)
    m = re.search(r'name="state" value="([^"]*)"', text)
    assert m, "未找到 state 隐藏字段"
    return html.unescape(m.group(1))


def test_plan_page_and_links():
    client, _ = _client()
    r = client.get("/")
    assert r.status_code == 200
    text = r.get_data(as_text=True)
    assert "开始定投计划" in text and "/valuation" in text

    r2 = client.get("/plan/new")
    assert r2.status_code == 200
    t2 = r2.get_data(as_text=True)
    assert "开始定投计划" in t2 and 'name="step" value="1"' in t2

    r3 = client.get("/valuation")
    assert r3.status_code == 200
    assert 'href="/"' in r3.get_data(as_text=True)


def test_wizard_creates_plan_and_account():
    client, repo = _client()
    r = client.post("/plan/new", data={"step": "1", "action": "next", "state": "{}"})
    assert r.status_code == 200 and "选基与周定投基数" in r.get_data(as_text=True)

    r = client.post("/plan/new", data={
        "step": "2", "action": "next", "state": _state_from(r),
        "codes_equity": "510300", "codes_gold": "518880",
        "codes_defensive": "510880", "monthly": "2000",
        "w_equity": "40", "w_gold": "10", "w_defensive": "50"})
    assert r.status_code == 200
    t = r.get_data(as_text=True)
    assert "设置" in t or "第 3 步" in t
    assert "开始条件" in t

    r = client.post("/plan/new", data={"step": "3", "action": "next",
                                       "state": _state_from(r)})
    assert r.status_code == 200 and "计划总资金" in r.get_data(as_text=True)

    r = client.post("/plan/new", data={"step": "4", "action": "next",
                                       "state": _state_from(r), "total": "100000"})
    assert r.status_code == 200
    t = r.get_data(as_text=True)
    assert "确认计划" in t
    assert "4000.00" in t and "10000.00" in t and "50000.00" in t  # 初始买入
    assert "500.00" in t                                            # 周定投
    assert "64000.00" in t and "36000.00" in t                      # 合计 / 剩余

    r = client.post("/plan/new", data={"step": "5", "action": "confirm",
                                       "state": _state_from(r)})
    assert r.status_code == 302 and r.headers["Location"].startswith("/")
    created = repo.created
    assert created is not None
    assert created["total_capital"] == 100000
    assert created["monthly_amount"] == 2000
    assert created["start_pct"] == 0.3 and created["high_pct"] == 0.7
    assert created["weights"] == {"equity": 0.4, "gold": 0.1, "defensive": 0.5}
    funds = {f["symbol"]: f for f in created["funds"]}
    assert funds["510300"]["index_code"] == "SH000300"
    assert funds["510300"]["venue"] == "etf" and funds["510300"]["category"] == "equity"
    assert funds["518880"]["category"] == "gold"
    assert funds["510880"]["category"] == "dividend"

    page = client.get("/")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "计划状态" in text and "510300" in text and "开始定投计划</a>" not in text


def test_wizard_back_keeps_inputs():
    client, _ = _client()
    r = client.post("/plan/new", data={"step": "3", "action": "back",
                                       "state": VALID_STATE_JSON})
    assert r.status_code == 200
    t = r.get_data(as_text=True)
    assert "选基与周定投基数" in t
    assert "510300" in t and 'value="2000"' in t and 'name="w_equity" value="40"' in t


def test_wizard_rejects_bad_inputs():
    client, _ = _client()
    base = {
        "step": "2", "action": "next", "state": "{}",
        "codes_equity": "510300", "codes_gold": "518880",
        "codes_defensive": "510880", "monthly": "2000",
        "w_equity": "40", "w_gold": "10", "w_defensive": "50"}

    def post(**over):
        return client.post("/plan/new", data={**base, **over}).get_data(as_text=True)

    assert "不在基金池" in post(codes_equity="000000")
    assert "不符合" in post(codes_equity="518880")
    assert "无法匹配" in post(codes_equity="999999")
    assert "重复" in post(codes_defensive="510300")
    assert "至少选一只" in post(codes_gold="")
    assert "合计" in post(w_defensive="40")
    assert "月闲置资金必须是数字" in post(monthly="abc")
    assert "月闲置资金必须大于 0" in post(monthly="0")


def test_wizard_rejects_bad_total():
    client, repo = _client()
    for bad in ("abc", "0"):
        r = client.post("/plan/new", data={
            "step": "4", "action": "next", "state": VALID_STATE_JSON, "total": bad})
        assert r.status_code == 200
        assert "计划总资金必须" in r.get_data(as_text=True)
    assert repo.created is None


def test_wizard_blocked_when_plan_exists():
    client, repo = _client()
    repo.plan = dict(plan_id=1, status="active", total_capital=100000,
                     monthly_amount=2000, start_pct=0.3, high_pct=0.7,
                     equity_weight=0.4, gold_weight=0.1, defensive_weight=0.5)
    assert client.get("/plan/new").status_code == 302
    assert client.post("/plan/new", data={"step": "1", "action": "next"}).status_code == 302
    assert "开始定投计划</a>" not in client.get("/").get_data(as_text=True)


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
