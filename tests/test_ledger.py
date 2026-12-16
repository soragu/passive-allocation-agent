"""执行落差台账的纯函数测试（不触网、不碰库）。

运行：python tests/test_ledger.py
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ledger import (exec_rate, export_csv, monthly_markdown, slippage_cost,
                    summarize, unexecuted)


def _row(**over):
    base = dict(run_id="2026-12-16-rebalance", data_date="2026-12-16",
                symbol="510300", action="buy", suggest_price=4.0,
                suggest_shares=500.0, suggest_value=2000.0, executed=False,
                exec_price=None, exec_date=None, slippage=None)
    base.update(over)
    return base


ROWS = [
    _row(),
    _row(symbol="510500", action="sell", suggest_price=6.0, suggest_shares=200.0,
         executed=True, exec_price=6.05, exec_date="2026-12-16", slippage=0.05),
    _row(symbol="510880", executed=True, exec_price=3.95,
         exec_date="2026-12-16", slippage=-0.05),
]


def test_exec_rate():
    assert exec_rate([]) is None
    assert exec_rate(ROWS) == 2 / 3
    assert exec_rate([_row()]) == 0.0


def test_unexecuted():
    assert [r["symbol"] for r in unexecuted(ROWS)] == ["510300"]


def test_slippage_cost_buy_is_cost_when_higher():
    assert slippage_cost(ROWS[2]) == -0.05 * 500.0
    assert slippage_cost(ROWS[0]) is None


def test_slippage_cost_sell_sign():
    # 卖出价 6.05 高于建议价 6.00 → 成本为负（多收 10 元）
    assert slippage_cost(ROWS[1]) == -10.0


def test_summarize():
    s = summarize(ROWS)
    assert s["total"] == 3 and s["executed"] == 2
    assert abs(s["rate"] - 2 / 3) < 1e-9
    assert s["unexecuted"] == 1
    assert abs(s["total_cost"] - (-25.0 - 10.0)) < 1e-9


def test_monthly_markdown_contains_rate_and_unexecuted():
    text = monthly_markdown("2026-12", ROWS)
    assert "# 月度执行落差报告 · 2026-12" in text
    assert "- 执行率：66.67%" in text
    assert "## 未执行清单" in text
    assert "| 2026-12-16 | 2026-12-16-rebalance | 510300 | 买入 | 500 | 2,000.00 |" in text
    assert "## 执行明细" in text


def test_monthly_markdown_empty():
    text = monthly_markdown("2026-12", [])
    assert "本月无建议记录" in text


def test_export_csv():
    # 沙箱禁止写 AppData 临时目录，临时文件放在仓库 runs/ 下
    root = Path(__file__).resolve().parents[1] / "runs"
    tmp = root / "_tmp_ledger_test"
    tmp.mkdir(parents=True, exist_ok=True)
    path = tmp / "execution_log.csv"
    try:
        n = export_csv(ROWS, path)
        assert n == 3
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 3
        assert rows[0]["executed"] == "N"
        assert rows[1]["action"] == "sell"
        assert float(rows[1]["slippage_cost"]) == -10.0
    finally:
        path.unlink(missing_ok=True)
        tmp.rmdir()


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
