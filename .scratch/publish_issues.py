"""把本地 tracker 的票据同步到 GitHub Issues（幂等）。

用法：
    python .scratch/publish_issues.py

Token 读取顺序：环境变量 GITHUB_TOKEN（或 GH_TOKEN）→ 项目根 .env 的 GITHUB_TOKEN。
本次同步 #09–#19（#01–#08 已在 GitHub）：
- 按依赖顺序创建（blocker 先创建，Blocked by 写入 GitHub issue 编号）
- #09、#10 是已完成票：创建后关闭
- #11–#19：打开并打 ready-for-agent 标签
- 已存在同标题 issue 时复用，不重复创建
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TICKETS = HERE / "passive-allocation" / "issues"
OWNER, REPO = "soragu", "passive-allocation-agent"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"

# key, file, deps (local ticket keys), completed
ORDER = [
    ("09", "09-valuation-page.md", [], True),
    ("10", "10-cleanup-and-baseline.md", [], True),
    ("11", "11-plan-page-and-wizard.md", [], False),
    ("12", "12-initial-buy-and-confirmation.md", ["11"], False),
    ("13", "13-equity-round-and-pyramid.md", ["12"], False),
    ("14", "14-plan-lifecycle.md", ["12", "13"], False),
    ("15", "15-weekly-dca.md", ["14"], False),
    ("16", "16-take-profit.md", ["15"], False),
    ("17", "17-manual-rebalance.md", ["13", "14"], False),
    ("18", "18-daily-check-and-push.md", ["16"], False),
    ("19", "19-valuation-watchlist.md", ["11"], False),
]


def _token() -> str:
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not tok:
        envf = ROOT / ".env"
        if envf.exists():
            for line in envf.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = re.match(r"\s*GITHUB_TOKEN\s*=\s*(.+?)\s*$", line)
                if m:
                    tok = m.group(1).strip().strip('"').strip("'")
                    break
    if not tok:
        raise SystemExit(
            "需要 GITHUB_TOKEN（环境变量或 .env；fine-grained PAT，Issues: Read and write）")
    return tok


S = requests.Session()
S.trust_env = False
S.headers.update({
    "User-Agent": "publish_issues.py",
    "Accept": "application/vnd.github+json",
    "Authorization": f"Bearer {_token()}",
})


def gh(method: str, path: str, **kw):
    r = S.request(method, API + path, timeout=30, **kw)
    if not r.ok:
        try:
            msg = r.json().get("message")
        except Exception:  # noqa: BLE001
            msg = r.text[:200]
        raise SystemExit(f"GitHub API {r.status_code} {method} {path}: {msg}")
    return r.json() if r.text else {}


def ticket_content(path: Path) -> tuple[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    title = ""
    body_lines: list[str] = []
    for line in lines:
        if not title and line.startswith("# "):
            m = re.match(r"^#\s*#?\s*(\d+)\s*[:：]\s*(.+)$", line)
            if m:
                title = f"{int(m.group(1)):02d}: {m.group(2).strip()}"
                continue
        body_lines.append(line)
    if not title:
        raise SystemExit(f"无法解析标题: {path.name}")
    body = [ln for ln in body_lines
            if not re.match(r"^\*\*(Blocked by|Status):\*\*", ln)]
    return title, "\n".join(body).strip()


def main() -> None:
    info = gh("GET", "")
    print(f"repo: {info.get('full_name')}  (open issues: {info.get('open_issues_count')})")

    labels = {l["name"] for l in gh("GET", "/labels?per_page=100")}
    if "ready-for-agent" not in labels:
        gh("POST", "/labels", json={
            "name": "ready-for-agent", "color": "0e8a16",
            "description": "Ready for an agent to pick up"})
        print("created label: ready-for-agent")

    existing: dict[str, dict] = {}
    page = 1
    while True:
        batch = gh("GET", f"/issues?state=all&per_page=100&page={page}")
        for it in batch:
            if "pull_request" in it:
                continue
            existing[it["title"]] = it
        if len(batch) < 100:
            break
        page += 1

    nums: dict[str, int] = {}
    for key, fname, deps, completed in ORDER:
        title, body = ticket_content(TICKETS / fname)
        refs = ([f"- #{nums[d]}  ({d})" for d in deps]
                if deps else ["- None (can start immediately)"])
        body = body + "\n\n## Blocked by\n" + "\n".join(refs)

        issue = existing.get(title)
        if issue:
            n = issue["number"]
            print(f"#{n}  {key}  {title}  (exists, reused)")
            if completed and issue["state"] == "open":
                gh("PATCH", f"/issues/{n}", json={"state": "closed"})
                print(f"    closed #{n}")
        else:
            issue = gh("POST", "/issues", json={
                "title": title, "body": body, "labels": ["ready-for-agent"]})
            n = issue["number"]
            print(f"#{n}  {key}  {issue['html_url']}")
            if completed:
                gh("PATCH", f"/issues/{n}", json={"state": "closed"})
                print(f"    closed #{n}")
        nums[key] = n

    print("\ndone:")
    for k in sorted(nums):
        print(f"  {k} -> #{nums[k]}")


if __name__ == "__main__":
    main()
