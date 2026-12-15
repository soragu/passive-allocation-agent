"""质量闸门纯函数测试：不依赖网络与数据库。

运行：python tests/test_gate.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd

from gate import (GateIssue, alert_markdown, check_prices, check_weights,
                  format_issues, run_gate)
from portfolio.models import CASH, TargetWeight


def _frame(last_date: str):
    return pd.DataFrame({"date": pd.to_datetime([last_date]), "close": [1.0]})


def _target(*pairs):
    return [TargetWeight(s, w) for s, w in pairs]


def test_weights_ok():
    assert check_weights(_target(("A", 0.6), (CASH, 0.4))) == []


def test_weights_not_100():
    issues = check_weights(_target(("A", 0.6), (CASH, 0.3)))
    assert len(issues) == 1
    assert issues[0].kind == "weights_not_100"
    assert "0.9000" in issues[0].detail


def test_prices_ok():
    frames = {"A": _frame("2026-12-14"), "B": _frame("2026-12-14")}
    assert check_prices(frames, "2026-12-14") == []


def test_stale_price_names_symbol_and_dates():
    frames = {"A": _frame("2026-12-11"), "B": _frame("2026-12-14")}
    issues = check_prices(frames, "2026-12-14")
    assert len(issues) == 1
    i = issues[0]
    assert i.kind == "stale_price" and i.symbol == "A"
    assert "2026-12-11" in i.detail and "2026-12-14" in i.detail


def test_missing_price():
    frames = {"A": None, "B": _frame("2026-12-14")}
    issues = check_prices(frames, "2026-12-14")
    assert [i.kind for i in issues] == ["missing_price"]
    assert issues[0].symbol == "A"


def test_missing_symbol_not_in_frames():
    frames = {"A": _frame("2026-12-14")}
    issues = check_prices(frames, "2026-12-14", symbols=["A", "B"])
    assert issues[0].kind == "missing_price" and issues[0].symbol == "B"


def test_run_gate_aggregates():
    frames = {"A": _frame("2026-12-11"), "B": _frame("2026-12-14")}
    issues = run_gate(frames, _target(("A", 0.5), (CASH, 0.4)), "2026-12-14")
    kinds = {i.kind for i in issues}
    assert kinds == {"weights_not_100", "stale_price"}


def test_format_and_alert():
    issues = [GateIssue("stale_price", "A", "最新交易日 2026-12-11 ≠ 预期 2026-12-14")]
    line = format_issues(issues)[0]
    assert "stale_price" in line and "A" in line and "2026-12-11" in line
    md = alert_markdown(issues)
    assert "数据质量告警" in md and "未生成" in md and "stale_price" in md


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
