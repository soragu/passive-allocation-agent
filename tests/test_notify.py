"""推送测试：注入假通道/假 session，不触网。

运行：python tests/test_notify.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from notify import (PushResult, alert_markdown, content_hash, make_push_id,
                    push_report, send_pushplus, send_wecom)


class FakeResp:
    def __init__(self, data, status=200):
        self._data = data
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, data, status=200):
        self.data = data
        self.status = status
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        return FakeResp(self.data, self.status)


def test_content_hash_and_push_id():
    assert len(content_hash("abc")) == 64
    assert (make_push_id("2026-12-16-rebalance", "abc")
            == make_push_id("2026-12-16-rebalance", "abc"))
    assert make_push_id("r", "a") != make_push_id("r", "b")
    assert make_push_id("r1", "a") != make_push_id("r2", "a")


def test_send_pushplus_success():
    s = FakeSession({"code": 200, "msg": "ok"})
    send_pushplus("tok", "title", "body", session=s)
    url, payload = s.calls[0]
    assert "pushplus.plus" in url
    assert payload["token"] == "tok" and payload["template"] == "markdown"


def test_send_pushplus_rejected():
    s = FakeSession({"code": 500, "msg": "bad"})
    try:
        send_pushplus("tok", "t", "c", session=s)
    except RuntimeError as e:
        assert "pushplus rejected" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_send_wecom_success_and_rejected():
    s = FakeSession({"errcode": 0})
    send_wecom("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x", "t", "c", session=s)
    assert s.calls[0][1]["msgtype"] == "markdown"
    s2 = FakeSession({"errcode": 93000, "errmsg": "invalid"})
    try:
        send_wecom("https://x", "t", "c", session=s2)
    except RuntimeError as e:
        assert "wecom rejected" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def _recorder():
    events = []

    def record(*args):
        events.append(args)

    return events, record


def test_accepted_on_primary():
    sent = []
    events, record = _recorder()
    channels = [("pushplus", lambda t, c: sent.append(("pushplus", t)))]
    r = push_report("run1", "T", "content", channels,
                    already_pushed=lambda pid: False, record=record,
                    sleep=lambda s: None)
    assert r.status == "accepted" and r.channel == "pushplus" and r.attempts == 1
    assert len(sent) == 1
    assert events[0][4] == "accepted" and events[0][3] == "pushplus"
    assert events[0][5] == 1


def test_fallback_on_primary_failure():
    calls = []

    def bad(t, c):
        calls.append("primary")
        raise RuntimeError("down")

    def good(t, c):
        calls.append("fallback")

    events, record = _recorder()
    r = push_report("run1", "T", "content",
                    [("pushplus", bad), ("wecom", good)],
                    already_pushed=lambda pid: False, record=record,
                    max_retries=2, sleep=lambda s: None)
    assert r.status == "accepted" and r.channel == "wecom" and r.attempts == 3
    assert calls == ["primary", "primary", "fallback"]
    assert events[0][3] == "wecom" and events[0][4] == "accepted"


def test_retry_then_success():
    n = {"i": 0}

    def flaky(t, c):
        n["i"] += 1
        if n["i"] < 2:
            raise RuntimeError("temp")

    events, record = _recorder()
    r = push_report("run1", "T", "content", [("pushplus", flaky)],
                    already_pushed=lambda pid: False, record=record,
                    max_retries=3, sleep=lambda s: None)
    assert r.status == "accepted" and r.attempts == 2


def test_all_channels_fail_records_failed():
    events, record = _recorder()

    def bad(t, c):
        raise RuntimeError("nope")

    r = push_report("run1", "T", "content",
                    [("pushplus", bad), ("wecom", bad)],
                    already_pushed=lambda pid: False, record=record,
                    max_retries=2, sleep=lambda s: None)
    assert r.status == "failed" and r.attempts == 4
    assert events[0][3] == "none" and events[0][4] == "failed"
    assert events[0][5] == 4 and "nope" in r.detail


def test_duplicate_skips_send():
    sent = []
    events, record = _recorder()
    r = push_report("run1", "T", "content",
                    [("pushplus", lambda t, c: sent.append(1))],
                    already_pushed=lambda pid: True, record=record,
                    sleep=lambda s: None)
    assert r.status == "duplicate" and sent == [] and events == []


def test_alert_markdown():
    r = PushResult("failed", None, "pid123", 6, "pushplus: RuntimeError: down")
    md = alert_markdown("2026-12-16-rebalance", r)
    assert "推送失败告警" in md and "pid123" in md and "6" in md and "down" in md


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
