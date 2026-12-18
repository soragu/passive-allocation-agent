"""#13 偏股轮次：低估开始与金字塔（纯规则 + 检查入口页面测试）。

不触网、不碰真实库。
运行：python tests/test_strategy_rounds.py
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from strategy import PYRAMID_LEVELS, evaluate_daily  # noqa: E402
from trades import TradeError, confirm_effect  # noqa: E402
from webapp.app import create_app  # noqa: E402

PLAN = {"total_capital": 100000, "start_pct": 0.30}
FUND = dict(symbol="510300", name="沪深300ETF华泰柏瑞", bucket="equity",
            index_code="SH000300", weight=0.4, venue="etf")
D = "2026-12-18"


def _market(price=4.0, score=0.20, price_date=D, score_date=D,
            run_date=D, data_date=D, symbol="510300", index="SH000300"):
    return {
        "run_date": run_date, "data_date": data_date,
        "prices": {symbol: {"price": price, "date": price_date}} if price is not None else {},
        "scores": {index: {"score": score, "date": score_date}} if score is not None else {},
    }


def _eval(**kw):
    return evaluate_daily(plan=PLAN, funds=kw.pop("funds", [FUND]),
                          rounds=kw.pop("rounds", []), levels=kw.pop("levels", []),
                          pending_initial=kw.pop("pending_initial", set()),
                          market=kw.pop("market", _market()))


# ------------------------------------------------------------------ pure rules
def test_start_condition_initial():
    r = _eval()
    assert not r["skipped"]
    s = r["suggestions"]
    assert len(s) == 1 and s[0]["kind"] == "initial"
    assert s[0]["shares"] == 1000.0          # U=4000, price 4.0 → 1000 股
    assert s[0]["price"] == 4.0

    assert _eval(market=_market(score=0.50))["suggestions"] == []
    assert _eval(pending_initial={"510300"})["suggestions"] == []


def test_round_exists_no_initial():
    rounds = [dict(round_id=1, symbol="510300", base_price=4.0)]
    r = _eval(rounds=rounds)
    assert r["suggestions"] == []            # 价格 4.0 未触发任何档位


def test_pyramid_levels_and_gap():
    rounds = [dict(round_id=1, symbol="510300", base_price=4.0)]
    r = _eval(rounds=rounds, market=_market(price=3.68))
    assert [(s["kind"], s["level_pct"], s["units"], s["shares"]) for s in r["suggestions"]] == [
        ("pyramid", 0.08, 1, 1000.0)]
    assert r["levels"][0]["level_pct"] == 0.08

    # 直接到 -16%：-8% 与 -16% 两档都触发（合计 3 份）
    r2 = _eval(rounds=rounds, market=_market(price=3.36))
    assert sorted(s["level_pct"] for s in r2["suggestions"]) == [0.08, 0.16]
    assert sum(s["units"] for s in r2["suggestions"]) == 3
    assert [s["shares"] for s in r2["suggestions"]] == [1100.0, 2300.0]

    # 已触发过 -8% 后，再跑只触发 -16%
    r3 = _eval(rounds=rounds,
               levels=[dict(round_id=1, kind="pyramid", level_pct=0.08)],
               market=_market(price=3.36))
    assert [s["level_pct"] for s in r3["suggestions"]] == [0.16]

    # 已触发 -8% 且价格停在 -8% → 不重复
    r4 = _eval(rounds=rounds,
               levels=[dict(round_id=1, kind="pyramid", level_pct=0.08)],
               market=_market(price=3.68))
    assert r4["suggestions"] == [] and r4["levels"] == []


def test_insufficient_lot():
    r = _eval(market=_market(price=100.0))   # U=4000 → 首次买入不足一手
    assert r["suggestions"] == []
    assert any("不足一手" in e for e in r["errors"])

    rounds = [dict(round_id=1, symbol="510300", base_price=100.0)]
    r2 = _eval(rounds=rounds, market=_market(price=92.0))
    assert r2["suggestions"] == []
    assert len(r2["levels"]) == 1 and r2["levels"][0]["shares"] == 0.0
    assert any("不足一手" in e for e in r2["errors"])


def test_otc_shares():
    fund = dict(FUND, venue="otc")
    r = _eval(funds=[fund], market=_market(price=1.25))
    assert r["suggestions"][0]["shares"] == 3200.0   # 4000 / 1.25


def test_stale_and_missing_data():
    r = _eval(market=_market(price_date="2026-12-17"))
    assert r["suggestions"] == [] and any("不是最新交易日" in e for e in r["errors"])
    r2 = _eval(market=_market(score_date="2026-12-17"))
    assert r2["suggestions"] == [] and any("估值日期" in e for e in r2["errors"])
    r3 = _eval(market=_market(price=None))
    assert r3["suggestions"] == [] and any("缺少最新行情" in e for e in r3["errors"])
    r4 = _eval(market=_market(score=None))
    assert r4["suggestions"] == [] and any("缺少估值数据" in e for e in r4["errors"])


def test_non_trading_day_skips():
    r = _eval(market=_market(run_date="2026-12-19", data_date="2026-12-18"))
    assert r["skipped"] is True and "非交易日" in r["reason"]
    assert r["suggestions"] == [] and r["levels"] == [] and r["errors"] == []


# ------------------------------------------------------------------ web flow
class FakeRepo:
    def __init__(self):
        self.plan = None
        self.funds = []
        self.trade_rows = []
        self.rounds = []
        self.level_rows = []
        self.cash = 200000.0
        self.holdings = {}
        self._seq = 0
        self._rseq = 0

    def seed(self, rounds=None, levels=None):
        self.plan = dict(plan_id=1, status="active", total_capital=100000,
                         monthly_amount=2000, start_pct=0.3, high_pct=0.7,
                         equity_weight=0.4, gold_weight=0.1, defensive_weight=0.5)
        self.funds = [dict(FUND, category="equity")]
        self.rounds = list(rounds or [])
        self.level_rows = list(levels or [])

    def latest_plan(self):
        return self.plan

    def plan_funds(self, plan_id):
        return self.funds

    def trades(self, plan_id):
        return [dict(t) for t in self.trade_rows]

    def active_rounds(self, plan_id):
        return [dict(r) for r in self.rounds if r["status"] == "active"]

    def round_levels(self, plan_id):
        ids = {r["round_id"] for r in self.rounds}
        return [dict(l) for l in self.level_rows if l["round_id"] in ids]

    def holdings_map(self):
        return dict(self.holdings)

    def add_suggestions(self, plan_id, suggestions=None, levels=None, round_updates=None):
        for upd in round_updates or []:
            for r in self.rounds:
                if r["round_id"] == int(upd["round_id"]):
                    if upd.get("next_dca_on"):
                        r["next_dca_on"] = upd["next_dca_on"]
                    if upd.get("original_shares") is not None:
                        r["original_shares"] = upd["original_shares"]
                    if upd.get("tp_rule"):
                        r["tp_rule"] = upd["tp_rule"]
        for lv in levels or []:
            self.level_rows.append(dict(
                id=len(self.level_rows) + 1, round_id=int(lv["round_id"]),
                kind=lv.get("kind") or "pyramid", level_pct=float(lv["level_pct"]),
                price=float(lv["price"]), shares=float(lv.get("shares") or 0.0)))
        by = {f["symbol"]: f for f in self.funds}
        for s in suggestions or []:
            self._seq += 1
            f = by.get(s["symbol"], {})
            self.trade_rows.append(dict(
                id=self._seq, plan_id=plan_id, round_id=s.get("round_id"),
                symbol=s["symbol"], name=f.get("name", ""), bucket=s.get("bucket"),
                category=f.get("category"), venue=f.get("venue"),
                action=s.get("action") or "buy", kind=s.get("kind") or "initial",
                suggest_shares=float(s["shares"]), suggest_price=float(s["price"]),
                exec_shares=None, exec_price=None, exec_on=None, status="pending"))
        return len(suggestions or [])

    def confirm_trade(self, trade_id, exec_price, exec_shares):
        t = next((x for x in self.trade_rows if x["id"] == trade_id), None)
        if t is None:
            raise TradeError("建议不存在")
        if t["status"] != "pending":
            raise TradeError("该建议已处理，不能重复确认")
        err, cash, held = confirm_effect(t["action"], exec_shares, exec_price,
                                         self.cash, self.holdings.get(t["symbol"], 0.0))
        if err:
            raise TradeError(err)
        self.cash, self.holdings[t["symbol"]] = cash, held
        t.update(exec_price=float(exec_price), exec_shares=float(exec_shares),
                 exec_on=date.today().isoformat(), status="confirmed")
        if t["kind"] == "initial" and t["bucket"] == "equity":
            self._rseq += 1
            t["round_id"] = self._rseq
            self.rounds.append(dict(
                round_id=self._rseq, plan_id=t["plan_id"], symbol=t["symbol"],
                started_on=date.today().isoformat(), base_price=float(exec_price),
                original_shares=None, tp_rule=None, next_dca_on=None, status="active"))
        if t["action"] == "sell" and t.get("round_id") is not None:
            rem = 0.0
            for x in self.trade_rows:
                if x.get("round_id") == t["round_id"] and x["status"] == "confirmed":
                    d = float(x.get("exec_shares") or 0)
                    rem += -d if x.get("action") == "sell" else d
            if rem <= 1e-9:
                for r in self.rounds:
                    if r["round_id"] == t["round_id"]:
                        r["status"] = "closed"

    def skip_trade(self, trade_id):
        t = next((x for x in self.trade_rows if x["id"] == trade_id), None)
        if t is None or t["status"] != "pending":
            raise TradeError("该建议已处理或不存在")
        t["status"] = "skipped"


def _fake_view():
    return {"data_date": None, "groups": [], "errors": []}


def _client(repo, market):
    app = create_app(repo, valuation_provider=_fake_view,
                     catalog_provider=lambda: {},
                     market_provider=lambda funds: market)
    return app.test_client()


def test_check_route_start_round_pyramid():
    repo = FakeRepo()
    repo.seed()
    market = _market()
    client = _client(repo, market)

    # 日检：低估开始 → initial 建议
    r = client.post("/plan/check")
    assert r.status_code == 200
    text = r.get_data(as_text=True)
    assert "已生成 1 条新建议" in text
    assert len(repo.trade_rows) == 1
    t = repo.trade_rows[0]
    assert t["kind"] == "initial" and t["symbol"] == "510300"
    assert t["suggest_shares"] == 1000.0 and t["status"] == "pending"
    assert "待确认建议" in client.get("/").get_data(as_text=True)

    # 确认 initial → 建轮（P0 = 实际成交价）
    r = client.post(f"/plan/trades/{t['id']}", data={
        "action": "confirm", "exec_price": "4.0", "exec_shares": "1000"})
    assert r.status_code == 302
    assert len(repo.rounds) == 1 and repo.rounds[0]["base_price"] == 4.0
    page = client.get("/").get_data(as_text=True)
    assert "偏股轮次状态" in page and "进行中" in page and "4.000" in page

    # 价格跌到 -16%：两档一起触发（合计 3 份），各自生成建议
    market["prices"]["510300"] = {"price": 3.36, "date": D}
    r = client.post("/plan/check")
    text = r.get_data(as_text=True)
    assert "已生成 2 条新建议" in text
    pyr = [x for x in repo.trade_rows if x["kind"] == "pyramid"]
    assert sorted(x["suggest_shares"] for x in pyr) == [1100.0, 2300.0]
    assert sorted(l["level_pct"] for l in repo.level_rows) == [0.08, 0.16]

    # 同日重复检查：不重复
    r = client.post("/plan/check")
    assert "已生成 0 条新建议" in r.get_data(as_text=True)
    assert len(repo.trade_rows) == 3
    assert len(repo.level_rows) == 2


def test_check_route_non_trading_and_stale():
    repo = FakeRepo()
    repo.seed()
    client = _client(repo, _market(run_date="2026-12-19"))
    r = client.post("/plan/check")
    assert "非交易日" in r.get_data(as_text=True)
    assert repo.trade_rows == []

    client2 = _client(repo, _market(price_date="2026-12-17"))
    r2 = client2.post("/plan/check")
    assert "不是最新交易日" in r2.get_data(as_text=True)
    assert repo.trade_rows == []

    client3 = _client(repo, _market(price=None))
    r3 = client3.post("/plan/check")
    assert "缺少最新行情" in r3.get_data(as_text=True)


def test_check_button_visible_and_pause_guard():
    repo = FakeRepo()
    repo.seed()
    client = _client(repo, _market())
    assert "/plan/check" in client.get("/").get_data(as_text=True)
    repo.plan["status"] = "paused"
    r = client.post("/plan/check")
    assert "不是进行中" in r.get_data(as_text=True)
    assert repo.trade_rows == []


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
