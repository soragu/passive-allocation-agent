"""#14 计划生命周期：暂停 / 结束 / 重开（页面流程测试，不触网、不碰真实库）。

运行：python tests/test_plan_lifecycle.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from webapp.app import create_app  # noqa: E402


class FakeRepo:
    def __init__(self):
        self.plan = None
        self.funds = []
        self.trade_rows = []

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

    def set_plan_status(self, plan_id, status):
        if status == "ended":
            self.plan["status"] = "ended"
            for t in self.trade_rows:
                if t["status"] == "pending":
                    t["status"] = "skipped"
        else:
            self.plan["status"] = status


def _seed(repo, status="active"):
    repo.plan = dict(plan_id=1, status=status, total_capital=100000,
                     monthly_amount=2000, start_pct=0.3, high_pct=0.7,
                     equity_weight=0.4, gold_weight=0.1, defensive_weight=0.5)
    repo.funds = [dict(symbol="510300", name="沪深300ETF华泰柏瑞", bucket="equity",
                       category="equity", index_code="SH000300", weight=0.4, venue="etf")]
    repo.trade_rows = [dict(
        id=1, plan_id=1, round_id=None, symbol="518880", name="黄金ETF华安",
        bucket="gold", category="gold", venue="etf", action="buy", kind="initial",
        suggest_shares=1300.0, suggest_price=7.5, exec_shares=None,
        exec_price=None, exec_on=None, status="pending")]


def _client(repo):
    app = create_app(repo, valuation_provider=lambda: {"data_date": None, "groups": [], "errors": []},
                     catalog_provider=lambda: {},
                     market_provider=lambda funds: {"skipped_market": True})
    return app.test_client()


def test_active_plan_page_has_lifecycle_buttons():
    repo = FakeRepo()
    _seed(repo)
    client = _client(repo)
    text = client.get("/").get_data(as_text=True)
    assert "/plan/pause" in text and "/plan/end" in text
    assert "/plan/check" in text and "/plan/resume" not in text


def test_pause_blocks_check_and_resume_restores():
    repo = FakeRepo()
    _seed(repo)
    client = _client(repo)
    assert client.get("/plan/new").status_code == 302   # 进行中时不能再建计划

    r = client.post("/plan/pause")
    assert r.status_code == 302 and repo.plan["status"] == "paused"
    text = client.get("/").get_data(as_text=True)
    assert "已暂停" in text and "/plan/resume" in text
    assert "/plan/check" not in text
    assert "待确认建议" in text                       # 暂停时待确认建议仍可确认
    r = client.post("/plan/check")
    assert "不是进行中" in r.get_data(as_text=True)

    r = client.post("/plan/resume")
    assert r.status_code == 302 and repo.plan["status"] == "active"
    assert "/plan/check" in client.get("/").get_data(as_text=True)


def test_end_skips_pending_and_allows_new_plan():
    repo = FakeRepo()
    _seed(repo)
    client = _client(repo)
    assert client.get("/plan/new").status_code == 302

    r = client.post("/plan/end")
    assert r.status_code == 302 and repo.plan["status"] == "ended"
    assert repo.trade_rows[0]["status"] == "skipped"
    text = client.get("/").get_data(as_text=True)
    assert "已结束" in text and "/plan/new" in text
    assert "/plan/check" not in text and "/plan/pause" not in text

    # 结束后可开始新计划（向导）
    assert client.get("/plan/new").status_code == 200
    r = client.post("/plan/new", data={"step": "1", "action": "next", "state": "{}"})
    assert r.status_code == 200
    assert "选基与周定投基数" in r.get_data(as_text=True)


def test_ended_plan_rejects_trade_action():
    repo = FakeRepo()
    _seed(repo, status="ended")
    repo.trade_rows[0]["status"] = "pending"      # 刻意留下一笔
    client = _client(repo)
    r = client.post("/plan/trades/1", data={"action": "confirm",
                                            "exec_price": "7.5", "exec_shares": "1300"})
    assert r.status_code == 400
    assert "计划已结束" in r.get_data(as_text=True)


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
