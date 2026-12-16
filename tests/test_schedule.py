"""调度与 replay 的纯函数测试（不触网、不碰库）。

运行：python tests/test_schedule.py
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from replay import replay_from_snapshot
from schedule import decide

DATES = {"2026-12-16"}


def _snap():
    return {
        "run_id": "2026-12-16-rebalance",
        "data_date": "2026-12-16",
        "cash": 1000.0,
        "target": [
            {"symbol": "510300", "name": "沪深300ETF", "asset_class": "equity",
             "tier": "core", "weight": 0.6},
            {"symbol": "cash", "name": "现金", "asset_class": "cash",
             "tier": "core", "weight": 0.4},
        ],
        "holdings": {"510300": 100.0},
        "prices": {"510300": 4.0},
        "policy": {"threshold": 0.05, "min_trade": 1000, "lot": 100,
                   "cash_tolerance": 0.01, "core_min": 0.7, "sat_max": 0.3},
        "dca_items": [],
        "class_weights": [1.0, 0.0],
        "report_sha256": "",
    }


def test_decide_weekend():
    assert decide(date(2026, 12, 19), DATES, True, True) == (False, False, "weekend")


def test_decide_non_trading_day():
    assert decide(date(2026, 12, 15), DATES, True, True) == \
        (False, False, "non_trading_day")


def test_decide_monthly_check():
    assert decide(date(2026, 12, 16), DATES, False, False) == \
        (True, False, "monthly_check")


def test_decide_half_year_fallback():
    assert decide(date(2027, 1, 4), {"2027-01-04"}, False, False) == \
        (True, True, "half_year_fallback")


def test_decide_dca_due():
    assert decide(date(2026, 12, 16), DATES, True, True) == \
        (True, False, "dca_due")


def test_decide_nothing_due():
    assert decide(date(2026, 12, 16), DATES, False, True) == \
        (False, False, "nothing_due")


def test_replay_is_deterministic():
    a = replay_from_snapshot(_snap())
    b = replay_from_snapshot(_snap())
    assert a == b
    assert "# 配置再平衡报告" in a
    assert "- 数据日期：2026-12-16" in a


def test_replay_reflects_snapshot_prices():
    s = _snap()
    s["prices"] = {"510300": 4.5}
    assert replay_from_snapshot(s) != replay_from_snapshot(_snap())


def test_replay_dca_items_roundtrip():
    s = _snap()
    s["dca_items"] = [dict(symbol="510300", name="沪深300ETF",
                           amount=2000.0, shares=400, filled=1600.0)]
    text = replay_from_snapshot(s)
    assert "## 本期定投" in text and "| 510300 | 2,000.00 | 400 | 1,600.00 |" in text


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
