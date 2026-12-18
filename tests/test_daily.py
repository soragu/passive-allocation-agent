"""#18 每日检查与条件推送（假数据、假推送通道）。

运行：python tests/test_daily.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from daily import format_push, push_daily, run_daily  # noqa: E402
from test_strategy_rounds import FakeRepo, _market  # noqa: E402
from webapp.app import create_app  # noqa: E402
from notify import PushResult  # noqa: E402


def _repo():
    repo = FakeRepo()
    repo.seed()
    return repo


def test_run_daily_creates_and_is_idempotent():
    repo = _repo()
    res = run_daily(repo, repo.plan, lambda funds: _market())
    assert res["ran"] and not res["skipped"]
    assert res["new"] == 1
    assert [t["kind"] for t in repo.trade_rows] == ["initial"]
    res2 = run_daily(repo, repo.plan, lambda funds: _market())
    assert res2["new"] == 0 and len(repo.trade_rows) == 1
    text = format_push(res)
    assert "新建议 1 条" in text and "低估开始" in text and "510300" in text


def test_non_trading_and_paused_do_not_create_or_push():
    repo = _repo()
    res = run_daily(repo, repo.plan, lambda funds: _market(run_date="2026-12-19"))
    assert res["skipped"] and res["new"] == 0 and repo.trade_rows == []
    calls = []
    assert push_daily(res, env={"PUSHPLUS_TOKEN": "x"},
                      pushplus_send=lambda *a: calls.append(a)) is False
    assert calls == []

    paused = dict(repo.plan, status="paused")
    res2 = run_daily(repo, paused, lambda funds: _market())
    assert not res2["ran"] and res2["new"] == 0
    assert push_daily(res2, env={"PUSHPLUS_TOKEN": "x"},
                      pushplus_send=lambda *a: calls.append(a)) is False


def test_push_only_when_new_and_fallback():
    repo = _repo()
    res = run_daily(repo, repo.plan, lambda funds: _market())
    calls = []
    assert push_daily(res, env={"PUSHPLUS_TOKEN": "x"},
                      pushplus_send=lambda tok, title, text: calls.append((tok, title, text))
                      ) is True
    assert len(calls) == 1 and "510300" in calls[0][2]

    # 无新建议 → 不推送
    assert push_daily({"ran": True, "new": 0, "suggestions": [], "errors": []},
                      env={"PUSHPLUS_TOKEN": "x"},
                      pushplus_send=lambda *a: calls.append(a)) is False
    assert len(calls) == 1

    # PushPlus 失败 → 企业微信降级
    def boom(*a):
        raise RuntimeError("pushplus down")

    wc = []
    assert push_daily(res, env={"PUSHPLUS_TOKEN": "x", "WECOM_WEBHOOK": "w"},
                      pushplus_send=boom,
                      wecom_send=lambda webhook, title, text: wc.append((webhook, title, text))
                      ) is True
    assert len(wc) == 1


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
