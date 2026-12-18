"""#15 周定投：等分、到期、高估暂停/恢复、不足一手、计划页展示（纯规则 + 路由）。

运行：python tests/test_strategy_dca.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from strategy import evaluate_daily  # noqa: E402
from test_strategy_rounds import D, FakeRepo, _client, _market  # noqa: E402

PLAN = {"total_capital": 100000, "start_pct": 0.30, "high_pct": 0.70,
        "monthly_amount": 2000}
FUND = dict(symbol="510300", name="沪深300ETF华泰柏瑞", bucket="equity",
            index_code="SH000300", weight=0.4, venue="etf")
ROUND = dict(round_id=1, symbol="510300", base_price=4.0, next_dca_on=D)


def _eval(**kw):
    plan = kw.pop("plan", PLAN)
    funds = kw.pop("funds", [FUND])
    return evaluate_daily(plan=plan, funds=funds, rounds=kw.pop("rounds", [ROUND]),
                          levels=[], pending_initial=set(),
                          market=kw.pop("market", _market()))


def _dca(result):
    return [s for s in result["suggestions"] if s["kind"] == "dca"]


def test_weekly_dca_due_and_advance():
    r = _eval()
    dca = _dca(r)
    assert len(dca) == 1
    assert dca[0]["shares"] == 100.0          # 2000/4/1 = 500 元；500/4 = 125 → 100 股
    assert r["round_updates"] == [{"round_id": 1, "next_dca_on": "2026-12-25"}]


def test_not_due_and_no_catchup():
    r = _eval(rounds=[dict(ROUND, next_dca_on="2026-12-25")])
    assert _dca(r) == [] and r["round_updates"] == []

    # 过期很久也只买一次，并推进到数据日期 + 7（不补投）
    r2 = _eval(rounds=[dict(ROUND, next_dca_on="2026-12-01")])
    assert len(_dca(r2)) == 1
    assert r2["round_updates"][0]["next_dca_on"] == "2026-12-25"


def test_high_valuation_pauses_and_resumes():
    high = _eval(market=_market(score=0.75))
    assert _dca(high) == [] and high["round_updates"] == []

    resumed = _eval(market=_market(score=0.65))
    assert len(_dca(resumed)) == 1


def test_split_among_equity_funds():
    funds = [
        dict(FUND, symbol="510300", weight=0.2),
        dict(FUND, symbol="510500", name="中证500ETF", index_code="SH000905", weight=0.2),
    ]
    plan = dict(PLAN, monthly_amount=4000)
    r = _eval(plan=plan, funds=funds)
    assert len(_dca(r)) == 1
    assert _dca(r)[0]["shares"] == 100.0      # 4000/4/2 = 500 元 → 100 股


def test_insufficient_lot_advances_with_error():
    r = _eval(plan=dict(PLAN, monthly_amount=200))
    assert _dca(r) == []
    assert any("不足一手" in e for e in r["errors"])
    assert r["round_updates"][0]["next_dca_on"] == "2026-12-25"


def test_dca_and_pyramid_can_coexist():
    r = _eval(market=_market(price=3.68))
    kinds = sorted(s["kind"] for s in r["suggestions"])
    assert kinds == ["dca", "pyramid"]


def test_route_dca_and_plan_page_shows_schedule():
    repo = FakeRepo()
    repo.seed(rounds=[dict(ROUND, started_on=D, original_shares=None,
                           tp_rule=None, status="active")])
    client = _client(repo, _market(price=4.0, score=0.2))
    r = client.post("/plan/check")
    text = r.get_data(as_text=True)
    assert "已生成 1 条新建议" in text
    dca = [t for t in repo.trade_rows if t["kind"] == "dca"]
    assert len(dca) == 1 and dca[0]["suggest_shares"] == 100.0
    assert repo.rounds[0]["next_dca_on"] == "2026-12-25"

    page = client.get("/").get_data(as_text=True)
    assert "下次定投日" in page and "周定投（元/周）" in page
    assert "500.00" in page and "2026-12-25" in page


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
