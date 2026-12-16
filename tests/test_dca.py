"""定投与核心/卫星提示的测试（纯函数，不触网）。

运行：python tests/test_dca.py
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from portfolio.dca import (advance, dca_shares, due_plans, is_due)
from portfolio.models import (CASH, DcaPlan, Instrument, Plan, Position,
                              Violation)
from report import render_report

INST = {
    "510300": Instrument("510300", "沪深300ETF", "equity", "core"),
    "159915": Instrument("159915", "创业板ETF", "equity", "satellite"),
}


def test_dca_shares_rounds_down_to_lot():
    order = dca_shares(DcaPlan("510300", 2000), 3.333)
    assert order.shares == 600
    assert order.symbol == "510300" and order.action == "buy"
    assert abs(order.filled - 1999.8) < 1e-6


def test_dca_shares_rejects_non_positive_price():
    for bad in (0, -1):
        try:
            dca_shares(DcaPlan("510300", 2000), bad)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {bad}")


def test_is_due():
    today = date(2026, 12, 15)
    assert is_due(DcaPlan("A", 100, next_date=date(2026, 12, 15)), today)
    assert is_due(DcaPlan("A", 100, next_date=date(2026, 12, 1)), today)
    assert not is_due(DcaPlan("A", 100, next_date=date(2026, 12, 20)), today)
    assert not is_due(DcaPlan("A", 100), today)


def test_advance_monthly_handles_month_end():
    p = DcaPlan("A", 100, next_date=date(2026, 1, 31))
    assert advance(p).next_date == date(2026, 2, 28)
    p2 = DcaPlan("A", 100, next_date=date(2026, 12, 15))
    assert advance(p2).next_date == date(2027, 1, 15)


def test_advance_weekly_and_unscheduled():
    p = DcaPlan("A", 100, period="weekly", next_date=date(2026, 12, 15))
    assert advance(p).next_date == date(2026, 12, 22)
    assert advance(DcaPlan("A", 100)).next_date is None


def test_due_plans_filters():
    today = date(2026, 12, 15)
    plans = [DcaPlan("A", 100, next_date=date(2026, 12, 1)),
             DcaPlan("B", 100, next_date=date(2027, 1, 1)),
             DcaPlan("C", 100)]
    assert [p.symbol for p in due_plans(plans, today)] == ["A"]


def test_render_dca_section():
    plan = Plan(positions=(Position(CASH, 1.0, 0.0),), breaches=(), orders=(),
                cash_before=0.0, cash_after=0.0, violations=(), feasible=True)
    items = [dict(symbol="510300", name="沪深300ETF", amount=2000.0,
                  shares=500, filled=2035.0)]
    text = render_report(plan, INST, 10000.0, "2026-12-15", dca_items=items)
    assert "## 本期定投" in text
    assert "| 510300 | 2,000.00 | 500 | 2,035.00 |" in text


def test_render_dca_empty():
    text = render_report(Plan(positions=(), breaches=(), orders=(),
                              cash_before=0.0, cash_after=0.0,
                              violations=(), feasible=True),
                         INST, 0.0, "2026-12-15", dca_items=[])
    assert "本期无到期定投计划" in text


def test_render_core_satellite_line_and_percent_violation():
    positions = (Position("510300", 0.6, 0.0), Position("159915", 0.4, 0.0),
                 Position(CASH, 0.0, 0.0))
    plan = Plan(positions=positions, breaches=(), orders=(), cash_before=0.0,
                cash_after=0.0,
                violations=(Violation("satellite_above_max", None, 0.4, 0.3),),
                feasible=False)
    text = render_report(plan, INST, 10000.0, "2026-12-15", dca_items=[],
                         class_weights=(0.6, 0.4))
    assert "- 目标核心 / 卫星：60.00% / 40.00%" in text
    assert "卫星权重高于上限" in text
    assert "实际 40.00%" in text and "阈值 30.00%" in text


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
