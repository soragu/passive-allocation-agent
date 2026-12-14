"""报告渲染测试：只断言输出文本，不碰网络与文件。

运行：python tests/test_report.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from portfolio.models import (CASH, Instrument, Order, Plan, Position, Violation)
from report import render_report

INST = {
    "510300": Instrument("510300", "沪深300ETF", "equity", "core"),
    "511010": Instrument("511010", "国债ETF", "bond", "core"),
}


def _plan_with_orders():
    return Plan(
        positions=(Position("510300", 0.70, 0.10),
                   Position("511010", 0.20, -0.10),
                   Position(CASH, 0.10, 0.00)),
        breaches=("510300", "511010"),
        orders=(Order("510300", "sell", 10000.0, 2500, 10175.0),
                Order("511010", "buy", 10000.0, 70, 9933.0)),
        cash_before=10000.0, cash_after=10242.0,
        violations=(), feasible=True,
    )


def test_header_and_totals():
    text = render_report(_plan_with_orders(), INST, 100000.0, "2026-12-11")
    assert "# 配置再平衡报告" in text
    assert "- 数据日期：2026-12-11" in text
    assert "- 账户总值：100,000.00" in text
    assert "- 可用现金：10,000.00" in text


def test_position_rows():
    text = render_report(_plan_with_orders(), INST, 100000.0, "2026-12-11")
    assert "| 510300 | 沪深300ETF | 70.00% | 60.00% | +10.00% |" in text
    assert "| 511010 | 国债ETF | 20.00% | 30.00% | -10.00% |" in text
    assert "| cash | 现金 | 10.00% | 10.00% | +0.00% |" in text


def test_order_rows():
    text = render_report(_plan_with_orders(), INST, 100000.0, "2026-12-11")
    assert "| 卖出 | 510300 | 10,175.00 | 2500 |" in text
    assert "| 买入 | 511010 | 9,933.00 | 70 |" in text


def test_no_orders_says_so():
    p = Plan(positions=(Position(CASH, 1.0, 0.0),), breaches=(),
             orders=(), cash_before=1000.0, cash_after=1000.0,
             violations=(), feasible=True)
    text = render_report(p, INST, 1000.0, "2026-12-11")
    assert "无交易" in text


def test_violations_are_rendered():
    p = Plan(positions=(), breaches=(), orders=(), cash_before=0.0, cash_after=0.0,
             violations=(Violation("untracked_holding", "C"),), feasible=False)
    text = render_report(p, INST, 0.0, "2026-12-11")
    assert "账户里有目标之外的持仓" in text
    assert "标的 C" in text
    assert "- 可行：否" in text


def test_render_is_deterministic():
    a = render_report(_plan_with_orders(), INST, 100000.0, "2026-12-11")
    b = render_report(_plan_with_orders(), INST, 100000.0, "2026-12-11")
    assert a == b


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
