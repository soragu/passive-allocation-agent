"""#17 手动再平衡：预览、二次确认、结束轮次、仅进行中计划可用。

运行：python tests/test_manual_rebalance.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fundpool import FundInfo  # noqa: E402
from webapp.app import create_app  # noqa: E402

CATALOG = {
    "510300": FundInfo("510300", "沪深300ETF华泰柏瑞", "指数型-股票", "etf", 4.0),
    "518880": FundInfo("518880", "黄金ETF华安", "指数型-其他", "etf", 7.5),
    "510880": FundInfo("510880", "红利ETF华泰柏瑞", "指数型-股票", "etf", 3.4),
}
FUNDS = [
    dict(symbol="510300", name="沪深300ETF华泰柏瑞", bucket="equity", category="equity",
         index_code="SH000300", weight=0.4, venue="etf"),
    dict(symbol="518880", name="黄金ETF华安", bucket="gold", category="gold",
         index_code=None, weight=0.1, venue="etf"),
    dict(symbol="510880", name="红利ETF华泰柏瑞", bucket="defensive", category="dividend",
         index_code=None, weight=0.5, venue="etf"),
]


class FakeRepo:
    def __init__(self):
        self.plan = None
        self.funds = []
        self.holdings = {}
        self.cash = 0.0
        self.trade_rows = []
        self.rounds = []
        self.level_rows = []
        self._seq = 0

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

    def account_cash(self):
        return float(self.cash)

    def add_suggestions(self, plan_id, suggestions=None, levels=None,
                        round_updates=None, close_rounds=False):
        by = {f["symbol"]: f for f in self.funds}
        for s in suggestions or []:
            self._seq += 1
            f = by.get(s["symbol"], {})
            self.trade_rows.append(dict(
                id=self._seq, plan_id=plan_id, round_id=s.get("round_id"),
                symbol=s["symbol"], name=f.get("name", ""), bucket=s.get("bucket"),
                category=f.get("category"), venue=f.get("venue"),
                action=s.get("action") or "buy", kind=s.get("kind") or "rebalance",
                suggest_shares=float(s["shares"]), suggest_price=float(s["price"]),
                exec_shares=None, exec_price=None, exec_on=None, status="pending"))
        if close_rounds:
            for r in self.rounds:
                if r["status"] == "active":
                    r["status"] = "closed"
                    r["original_shares"] = None
                    r["tp_rule"] = None
        return len(suggestions or [])


def _seed(repo, status="active"):
    repo.plan = dict(plan_id=1, status=status, total_capital=100000,
                     monthly_amount=2000, start_pct=0.3, high_pct=0.7,
                     equity_weight=0.4, gold_weight=0.1, defensive_weight=0.5)
    repo.funds = [dict(f) for f in FUNDS]
    repo.holdings = {"510300": 1000.0}
    repo.cash = 10000.0
    repo.rounds = [dict(round_id=1, plan_id=1, symbol="510300", base_price=4.0,
                        original_shares=1000.0, tp_rule="target", next_dca_on=None,
                        started_on="2026-12-18", status="active")]


def _client(repo, catalog=None):
    cat = catalog if catalog is not None else CATALOG
    app = create_app(repo,
                     valuation_provider=lambda: {"data_date": None, "groups": [], "errors": []},
                     catalog_provider=lambda: cat,
                     market_provider=lambda funds: {})
    return app.test_client()


def test_preview_and_confirm():
    repo = FakeRepo()
    _seed(repo)
    client = _client(repo)

    # 计划页有手动再平衡入口
    assert "/plan/rebalance" in client.get("/").get_data(as_text=True)

    r = client.get("/plan/rebalance")
    assert r.status_code == 200
    text = r.get_data(as_text=True)
    assert "平衡后的资金分布" in text and "买入" in text and "预计剩余现金" in text
    # 计划内总资产 = 现金 10000 + 510300 1000 股 × 4.0 = 14000
    assert "14000.00" in text
    # 目标：510300 5600 → 1400 股（当前 1000 → 买 400）；518880 1400 → 100 股；510880 7000 → 2000 股
    assert "1400.00" in text and "400.00" in text and "2000.00" in text
    assert "850.00" in text                      # 预计剩余现金
    assert repo.trade_rows == []                 # 预览阶段不生成建议

    r = client.post("/plan/rebalance/confirm")
    assert r.status_code == 302
    assert len(repo.trade_rows) == 3
    assert all(t["kind"] == "rebalance" and t["action"] == "buy"
               and t["status"] == "pending" for t in repo.trade_rows)
    assert sorted(t["suggest_shares"] for t in repo.trade_rows) == [100.0, 400.0, 2000.0]
    # 二次确认即结束所有进行中的轮次
    assert repo.rounds[0]["status"] == "closed"
    assert repo.rounds[0]["original_shares"] is None and repo.rounds[0]["tp_rule"] is None


def test_only_active_plan_can_rebalance():
    repo = FakeRepo()
    _seed(repo, status="paused")
    client = _client(repo)
    r = client.get("/plan/rebalance")
    assert r.status_code == 200
    assert "只有进行中的计划可以手动再平衡" in r.get_data(as_text=True)
    r = client.post("/plan/rebalance/confirm")
    assert r.status_code == 200
    assert "只有进行中的计划可以手动再平衡" in r.get_data(as_text=True)
    assert repo.trade_rows == []


def test_missing_price_blocks_confirm():
    cat = dict(CATALOG)
    cat["518880"] = FundInfo("518880", "黄金ETF华安", "指数型-其他", "etf", None)
    repo = FakeRepo()
    _seed(repo)
    client = _client(repo, catalog=cat)
    r = client.get("/plan/rebalance")
    text = r.get_data(as_text=True)
    assert "缺少最新价格" in text
    assert "/plan/rebalance/confirm" not in text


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
