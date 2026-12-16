"""微信推送：PushPlus 主通道 + 企业微信机器人降级，带重试与幂等。

只记受理（accepted）/ 失败（failed），不做送达回执。
幂等键：push_id = run_id + content_hash。
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

import requests

PUSHPLUS_URL = "https://www.pushplus.plus/send"
HEADERS = {"User-Agent": "passive-allocation-agent"}


@dataclass(frozen=True)
class PushResult:
    status: str            # accepted | duplicate | failed
    channel: str | None
    push_id: str
    attempts: int
    detail: str = ""


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_push_id(run_id: str, text: str) -> str:
    return f"{run_id}:{content_hash(text)[:16]}"


def _session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False          # 绕开系统代理（本机代理连不上外网推送接口）
    s.headers.update(HEADERS)
    return s


def send_pushplus(token: str, title: str, content: str,
                  timeout: float = 10.0, session=None) -> None:
    s = session or _session()
    r = s.post(PUSHPLUS_URL, json={"token": token, "title": title,
                                   "content": content, "template": "markdown"},
               timeout=timeout)
    r.raise_for_status()
    data = r.json()
    if data.get("code") != 200:
        raise RuntimeError(f"pushplus rejected: code={data.get('code')} "
                           f"msg={data.get('msg')}")


def send_wecom(webhook: str, title: str, content: str,
               timeout: float = 10.0, session=None) -> None:
    s = session or _session()
    r = s.post(webhook,
               json={"msgtype": "markdown",
                     "markdown": {"content": f"## {title}\n{content}"}},
               timeout=timeout)
    r.raise_for_status()
    data = r.json()
    if data.get("errcode") != 0:
        raise RuntimeError(f"wecom rejected: errcode={data.get('errcode')} "
                           f"errmsg={data.get('errmsg')}")


def push_report(run_id: str, title: str, content: str, channels,
                *, already_pushed, record, max_retries: int = 3,
                backoff: float = 1.0, sleep=time.sleep) -> PushResult:
    """依次尝试每个通道；每个通道失败后重试，成功即停。

    channels: [(通道名, send(title, content))]，主通道在前。
    already_pushed(push_id) -> bool
    record(push_id, run_id, content_hash, channel, status, attempts)
    """
    pid = make_push_id(run_id, content)
    if already_pushed(pid):
        return PushResult("duplicate", None, pid, 0)

    attempts = 0
    last_err = ""
    for name, send in channels:
        for i in range(max_retries):
            attempts += 1
            try:
                send(title, content)
            except Exception as e:  # noqa: BLE001
                last_err = f"{name}: {type(e).__name__}: {e}"
                if i < max_retries - 1:
                    sleep(backoff * (i + 1))
                continue
            record(pid, run_id, content_hash(content), name, "accepted", attempts)
            return PushResult("accepted", name, pid, attempts)
    record(pid, run_id, content_hash(content), "none", "failed", attempts)
    return PushResult("failed", None, pid, attempts, last_err)


def alert_markdown(run_id: str, result: PushResult) -> str:
    return "\n".join([
        "# 推送失败告警", "",
        f"- run_id：{run_id}",
        f"- push_id：{result.push_id}",
        f"- 尝试次数：{result.attempts}",
        f"- 最后错误：{result.detail}",
        "",
    ])
