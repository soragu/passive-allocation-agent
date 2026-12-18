"""#16 止盈：目标 / 估值、先到先执行、同日目标优先、S0 冻结、阶梯触发、轮次结束。

运行：python tests/test_strategy_takeprofit.py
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
ROUND = dict(round_id=1, symbol="510300", base_price=4.0, original_shares=None,
             tp_rule=None, next_dca_on=None)
TRADE = dict(id=1, round_id=1, symbol="510300", kind="initial",
             exec_shares=1000.0, status="confirmed")


def _eval(**kw):
    return evaluate_daily(
        plan=PLAN, funds=kw.pop("funds", [FUND]), rounds=kw.pop("rounds", [ROUND]),
        levels=kw.pop("levels", []), pending_initial=set(),
        market=kw.pop("market", _market(price=5.2, score=0.30)),
        holdings=kw.pop("holdings", {"510300": 1000.0}),
        confirmed_trades=kw.pop("confirmed", [TRADE]))


def _tp(result):
    return [s for s in result["suggestions"] if s["kind"] == "tp"]


# ------------------------------------------------------------------ pure rules
def test_target_first_trigger():
    r = _eval()
    tp = _tp(r)
    assert len(tp) == 1 and tp[0]["action"] == "sell"
    assert tp[0]["shares"] == 500.0 and tp[0]["level_pct"] == 0.50
    assert r["round_updates"] == [{"round_id": 1, "original_shares": 1000.0,
                                   "tp_rule": "target"}]
    assert r["levels"][-1]["kind"] == "tp"


def test_valuation_first_trigger():
    r = _eval(market=_market(price=4.0, score=0.75))
    tp = _tp(r)
    assert len(tp) == 1 and tp[0]["shares"] == 200.0 and tp[0]["level_pct"] == 0.20
    assert r["round_updates"][0]["tp_rule"] == "valuation"


def test_same_day_target_priority():
    r = _eval(market=_market(price=5.2, score=0.75))
    tp = _tp(r)
    assert [s["level_pct"] for s in tp] == [0.50]
    assert r["round_updates"][0]["tp_rule"] == "target"


def test_ladder_every_5_percent_from_last_trigger():
    rounds = [dict(ROUND, tp_rule="target", original_shares=1000.0)]
    levels = [dict(round_id=1, kind="tp", level_pct=0.50, price=5.2)]
    r = _eval(rounds=rounds, levels=levels, market=_market(price=5.46, score=0.3))
    tp = _tp(r)
    assert len(tp) == 1 and tp[0]["shares"] == 100.0 and tp[0]["level_pct"] == 0.10
    assert r["round_updates"] == []

    same = _eval(rounds=rounds, levels=levels, market=_market(price=5.45, score=0.3))
    assert _tp(same) == []

    # 规则一旦选定，另一套条件不再触发（高估也不改规则）
    other = _eval(rounds=rounds, levels=levels, market=_market(price=5.0, score=0.8))
    assert _tp(other) == []


def test_s0_includes_dca_excludes_pyramid():
    confirmed = [
        dict(TRADE),
        dict(TRADE, id=2, kind="dca", exec_shares=100.0),
        dict(TRADE, id=3, kind="pyramid", exec_shares=500.0),
    ]
    r = _eval(confirmed=confirmed, holdings={"510300": 1600.0})
    tp = _tp(r)
    assert r["round_updates"][0]["original_shares"] == 1100.0
    assert tp[0]["shares"] == 500.0          # 1100*50%=550 → 向下取整 500 股


def test_holdings_cap():
    r = _eval(holdings={"510300": 400.0})
    assert _tp(r)[0]["shares"] == 400.0


def test_otc_shares_are_fractional():
    fund = dict(FUND, venue="otc")
    r = _eval(funds=[fund], market=_market(price=5.2, score=0.3),
              confirmed=[dict(TRADE, exec_shares=1000.0)], holdings={"510300": 1000.0})
    assert _tp(r)[0]["shares"] == 500.0


def test_insufficient_lot_no_rule_freeze():
    r = _eval(confirmed=[dict(TRADE, exec_shares=100.0)], holdings={"510300": 100.0})
    assert _tp(r) == [] and r["levels"] == [] and r["round_updates"] == []
    assert any("不足一手" in e for e in r["errors"])


def test_route_tp_and_round_close():
    repo = FakeRepo()
    repo.seed(rounds=[dict(ROUND, plan_id=1, started_on=D, status="active")])
    repo.holdings = {"510300": 1000.0}
    repo.trade_rows = [dict(
        id=1, plan_id=1, round_id=1, symbol="510300", name="沪深300ETF华泰柏瑞",
        bucket="equity", category="equity", venue="etf", action="buy",
        kind="initial", suggest_shares=1000.0, suggest_price=4.0,
        exec_shares=1000.0, exec_price=4.0, exec_on=D, status="confirmed")]
    market = _market(price=5.2, score=0.30)
    client = _client(repo, market)

    r = client.post("/plan/check")
    assert "已生成 1 条新建议" in r.get_data(as_text=True)
    tp = [t for t in repo.trade_rows if t["kind"] == "tp"]
    assert len(tp) == 1 and tp[0]["action"] == "sell" and tp[0]["suggest_shares"] == 500.0
    assert repo.rounds[0]["tp_rule"] == "target"
    assert repo.rounds[0]["original_shares"] == 1000.0
    page = client.get("/").get_data(as_text=True)
    assert "目标止盈" in page and "卖 50%" in page

    # 同一价格重复检查：不重复
    r = client.post("/plan/check")
    assert "已生成 0 条新建议" in r.get_data(as_text=True)

    # 结束轮次：确认一笔把持仓清零的卖出
    repo.trade_rows.append(dict(
        id=99, plan_id=1, round_id=1, symbol="510300", name="沪深300ETF华泰柏瑞",
        bucket="equity", category="equity", venue="etf", action="sell",
        kind="tp", suggest_shares=1000.0, suggest_price=5.2, exec_shares=None,
        exec_price=None, exec_on=None, status="pending"))
    r = client.post("/plan/trades/99", data={"action": "confirm",
                                            "exec_price": "5.2", "exec_shares": "1000"})
    assert r.status_code == 302
    assert repo.rounds[0]["status"] == "closed"
    page = client.get("/").get_data(as_text=True)
    assert "未开始（等待低估）" in page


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
