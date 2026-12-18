"""#12 初始买满建议与成交确认记账：纯逻辑 + 页面流程测试。

不触网、不碰真实库：基金池用假目录，仓储用 FakeRepo。
运行：python tests/test_plan_trades.py
"""
import html
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fundpool import FundInfo  # noqa: E402
from trades import TradeError, confirm_effect, initial_offers, suggest_buy_shares  # noqa: E402
from webapp.app import create_app  # noqa: E402

CATALOG = {
    "510300": FundInfo("510300", "沪深300ETF华泰柏瑞", "指数型-股票", "etf", 4.0),
    "518880": FundInfo("518880", "黄金ETF华安", "指数型-其他", "etf", 7.5),
    "510880": FundInfo("510880", "红利ETF华泰柏瑞", "指数型-股票", "etf", 3.4),
    "000999": FundInfo("000999", "易方达纯债债券A", "债券型-长债", "otc", 1.25),
}

FUNDS = [
    dict(symbol="510300", name="沪深300ETF华泰柏瑞", bucket="equity", category="equity",
         index_code="SH000300", venue="etf"),
    dict(symbol="518880", name="黄金ETF华安", bucket="gold", category="gold",
         index_code=None, venue="etf"),
    dict(symbol="510880", name="红利ETF华泰柏瑞", bucket="defensive", category="dividend",
         index_code=None, venue="etf"),
]

GOLD_TRADE = dict(symbol="518880", bucket="gold", action="buy", kind="initial",
                  shares=1300.0, price=7.5)
DIV_TRADE = dict(symbol="510880", bucket="defensive", action="buy", kind="initial",
                 shares=14700.0, price=3.4)


# ------------------------------------------------------------------ pure logic
def test_suggest_buy_shares():
    assert suggest_buy_shares(10000, 7.5, "etf") == 1300.0
    assert suggest_buy_shares(500, 7.5, "etf") is None          # 不足一手
    assert suggest_buy_shares(10000, 1.25, "otc") == 8000.0
    assert suggest_buy_shares(10000, 0, "etf") is None
    assert suggest_buy_shares(0, 2.0, "etf") is None


def test_confirm_effect():
    err, cash, held = confirm_effect("buy", 1000, 4.0, 10000, 0)
    assert err is None and abs(cash - 6000) < 1e-9 and held == 1000
    err, _, _ = confirm_effect("buy", 1000, 4.0, 100, 0)
    assert "现金不足" in err
    err, cash, held = confirm_effect("sell", 400, 5.0, 10000, 1000)
    assert err is None and abs(cash - 12000) < 1e-9 and held == 600
    err, _, _ = confirm_effect("sell", 1400, 5.0, 10000, 1000)
    assert "卖出份额超过持仓" in err
    assert "大于 0" in confirm_effect("buy", 0, 4.0, 10000, 0)[0]
    assert "大于 0" in confirm_effect("buy", 100, 0, 10000, 0)[0]
    assert "未知" in confirm_effect("hold", 100, 4.0, 10000, 0)[0]


def test_initial_offers_etf_and_errors():
    rows = [
        dict(symbol="510300", name="沪深300ETF华泰柏瑞", bucket="equity", venue="etf", initial=4000),
        dict(symbol="518880", name="黄金ETF华安", bucket="gold", venue="etf", initial=10000),
        dict(symbol="510880", name="红利ETF华泰柏瑞", bucket="defensive", venue="etf", initial=50000),
    ]
    trades, errors = initial_offers(rows, CATALOG)
    assert not errors
    by = {t["symbol"]: t for t in trades}
    assert "510300" not in by                      # 偏股桶不在此生成
    assert by["518880"]["shares"] == 1300.0 and by["518880"]["price"] == 7.5
    assert by["510880"]["shares"] == 14700.0
    assert all(t["kind"] == "initial" and t["action"] == "buy" for t in trades)

    cat_no = dict(CATALOG)
    cat_no["518880"] = FundInfo("518880", "黄金ETF华安", "指数型-其他", "etf", None)
    trades, errors = initial_offers(rows, cat_no)
    assert any("缺少最新价格" in e for e in errors)
    assert "518880" not in {t["symbol"] for t in trades}

    tiny = [dict(symbol="518880", name="黄金ETF华安", bucket="gold", venue="etf", initial=500)]
    trades, errors = initial_offers(tiny, CATALOG)
    assert any("不足一手" in e for e in errors) and trades == []


def test_initial_offers_otc():
    rows = [dict(symbol="000999", name="易方达纯债债券A", bucket="defensive",
                 venue="otc", initial=30000)]
    trades, errors = initial_offers(rows, CATALOG)
    assert not errors
    assert trades[0]["shares"] == 24000.0       # 30000 / 1.25
    assert trades[0]["price"] == 1.25


# ------------------------------------------------------------------ web flow
class FakeRepo:
    def __init__(self):
        self.plan = None
        self.funds = []
        self.trade_rows = []
        self.cash = 10000.0
        self.holdings = {}
        self.created = None
        self._seq = 0

    def latest_plan(self):
        return self.plan

    def plan_funds(self, plan_id):
        return self.funds

    def trades(self, plan_id):
        return [dict(t) for t in self.trade_rows]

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
        by = {f["symbol"]: f for f in self.funds}
        self.trade_rows = []
        for t in kw.get("trades") or []:
            f = by.get(t["symbol"], {})
            self._seq += 1
            self.trade_rows.append(dict(
                id=self._seq, plan_id=1, round_id=None, symbol=t["symbol"],
                name=f.get("name", ""), bucket=t.get("bucket") or f.get("bucket"),
                category=f.get("category"), venue=f.get("venue"),
                action=t.get("action") or "buy", kind=t.get("kind") or "initial",
                suggest_shares=float(t["shares"]), suggest_price=float(t["price"]),
                exec_shares=None, exec_price=None, exec_on=None,
                status="pending", created_at=None, confirmed_at=None))
        return 1

    def _find(self, trade_id):
        for t in self.trade_rows:
            if t["id"] == trade_id:
                return t
        raise TradeError("建议不存在")

    def confirm_trade(self, trade_id, exec_price, exec_shares):
        t = self._find(trade_id)
        if t["status"] != "pending":
            raise TradeError("该建议已处理，不能重复确认")
        err, cash, held = confirm_effect(
            t["action"], exec_shares, exec_price, self.cash,
            self.holdings.get(t["symbol"], 0.0))
        if err:
            raise TradeError(err)
        self.cash, self.holdings[t["symbol"]] = cash, held
        t.update(exec_price=float(exec_price), exec_shares=float(exec_shares),
                 exec_on=date.today().isoformat(), status="confirmed")

    def skip_trade(self, trade_id):
        t = self._find(trade_id)
        if t["status"] != "pending":
            raise TradeError("该建议已处理或不存在")
        t["status"] = "skipped"


def _seed_plan(repo, trades=None):
    repo.create_plan(
        total_capital=100000, monthly_amount=2000, start_pct=0.3, high_pct=0.7,
        weights={"equity": 0.4, "gold": 0.1, "defensive": 0.5},
        funds=FUNDS, trades=trades or [])


def _fake_view():
    return {"data_date": None, "groups": [], "errors": []}


def _client(repo, catalog=None):
    cat = catalog if catalog is not None else CATALOG
    app = create_app(repo, valuation_provider=_fake_view,
                     catalog_provider=lambda: cat)
    return app.test_client()


def _state_from(resp):
    text = resp.get_data(as_text=True)
    m = re.search(r'name="state" value="([^"]*)"', text)
    return html.unescape(m.group(1)) if m else "{}"


def _run_wizard_to_confirm(client):
    r = client.post("/plan/new", data={"step": "1", "action": "next", "state": "{}"})
    r = client.post("/plan/new", data={
        "step": "2", "action": "next", "state": _state_from(r),
        "codes_equity": "510300", "codes_gold": "518880",
        "codes_defensive": "510880", "monthly": "2000",
        "w_equity": "40", "w_gold": "10", "w_defensive": "50"})
    r = client.post("/plan/new", data={"step": "3", "action": "next",
                                       "state": _state_from(r)})
    r = client.post("/plan/new", data={"step": "4", "action": "next",
                                       "state": _state_from(r), "total": "100000"})
    r = client.post("/plan/new", data={"step": "5", "action": "confirm",
                                       "state": _state_from(r)})
    return r


def test_plan_page_confirm_and_skip():
    repo = FakeRepo()
    _seed_plan(repo, trades=[GOLD_TRADE, DIV_TRADE])
    client = _client(repo)

    text = client.get("/").get_data(as_text=True)
    assert "待确认建议" in text and "初始买入" in text
    assert "518880" in text and "7.500" in text and "1300.00" in text
    assert "/plan/trades/1" in text

    r = client.post("/plan/trades/1", data={
        "action": "confirm", "exec_price": "7.6", "exec_shares": "1200"})
    assert r.status_code == 302
    assert repo.trade_rows[0]["status"] == "confirmed"
    assert abs(repo.cash - (10000 - 1200 * 7.6)) < 1e-6
    assert repo.holdings["518880"] == 1200

    page = client.get("/").get_data(as_text=True)
    assert "已确认" in page and "计划成交记录" in page

    # 已处理的建议不能重复确认
    r = client.post("/plan/trades/1", data={
        "action": "confirm", "exec_price": "7.6", "exec_shares": "1200"})
    assert r.status_code == 400
    assert "已处理" in r.get_data(as_text=True)

    # 跳过第二条（不改账户）
    cash_before = repo.cash
    r = client.post("/plan/trades/2", data={"action": "skip"})
    assert r.status_code == 302
    assert repo.trade_rows[1]["status"] == "skipped"
    assert repo.cash == cash_before
    page = client.get("/").get_data(as_text=True)
    assert "已跳过" in page


def test_confirm_rejects_insufficient_cash():
    repo = FakeRepo()
    repo.cash = 100.0
    _seed_plan(repo, trades=[GOLD_TRADE])
    client = _client(repo)
    r = client.post("/plan/trades/1", data={
        "action": "confirm", "exec_price": "7.5", "exec_shares": "1300"})
    assert r.status_code == 400
    assert "现金不足" in r.get_data(as_text=True)
    assert repo.trade_rows[0]["status"] == "pending"
    assert repo.cash == 100.0 and repo.holdings == {}


def test_confirm_rejects_oversell():
    repo = FakeRepo()
    _seed_plan(repo, trades=[dict(symbol="518880", bucket="gold", action="sell",
                                  kind="tp", shares=500.0, price=7.5)])
    client = _client(repo)
    r = client.post("/plan/trades/1", data={
        "action": "confirm", "exec_price": "7.5", "exec_shares": "500"})
    assert r.status_code == 400
    assert "卖出份额超过持仓" in r.get_data(as_text=True)
    assert repo.trade_rows[0]["status"] == "pending"


def test_confirm_rejects_bad_numbers():
    repo = FakeRepo()
    _seed_plan(repo, trades=[GOLD_TRADE])
    client = _client(repo)
    r = client.post("/plan/trades/1", data={
        "action": "confirm", "exec_price": "abc", "exec_shares": "1300"})
    assert r.status_code == 400
    assert "必须是数字" in r.get_data(as_text=True)
    assert repo.trade_rows[0]["status"] == "pending"


def test_wizard_creates_initial_offers():
    repo = FakeRepo()
    client = _client(repo)
    r = _run_wizard_to_confirm(client)
    assert r.status_code == 302
    created = repo.created
    assert created is not None
    trades = created["trades"]
    by = {t["symbol"]: t for t in trades}
    assert set(by) == {"518880", "510880"}        # 黄金 + 红利；偏股不在此
    assert by["518880"]["shares"] == 1300.0 and by["518880"]["kind"] == "initial"
    assert by["510880"]["shares"] == 14700.0
    page = client.get("/").get_data(as_text=True)
    assert "待确认建议" in page and "518880" in page and "510880" in page


def test_wizard_blocks_when_price_missing():
    cat = dict(CATALOG)
    cat["518880"] = FundInfo("518880", "黄金ETF华安", "指数型-其他", "etf", None)
    repo = FakeRepo()
    client = _client(repo, catalog=cat)
    r = _run_wizard_to_confirm(client)
    assert r.status_code == 200
    assert "缺少最新价格" in r.get_data(as_text=True)
    assert repo.created is None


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
