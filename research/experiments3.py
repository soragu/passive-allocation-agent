"""E10：LLM + 消息面选股信号实验。

- 消息源：东财公告 np-anotice-stock（市场级，自带 stock_code + notice_date + title）
- LLM：本机 Ollama qwen3.5:9b，对「匿名化后的标题」输出 -2..2 情绪分
- 指标：情绪分 vs 未来 5/10 日超额收益（相对沪深300）的 Spearman IC + 随机对照

分两步运行：
  python experiments3.py --fetch-only   # 拉公告并计数
  python experiments3.py --score        # LLM 打分（慢，缓存）
  python experiments3.py --report       # 用已缓存分数算 IC
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import numpy as np
import pandas as pd
import requests
from scipy import stats

ROOT = Path(__file__).parent
CACHE = ROOT / "cache"
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

ANNS = CACHE / "anns.json"
SCORES = CACHE / "llm_scores.json"

WINDOW_START = "2026-10-01"
WINDOW_END = "2026-11-24"   # 留出约 10 个交易日的 forward 窗口（数据到 2026-12-11）
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"}
ANN_URL = "https://np-anotice-stock.eastmoney.com/api/security/ann"
OLLAMA = "http://127.0.0.1:11434/api/generate"
MODEL = "qwen3.5:9b"


def fetch_anns() -> list[dict]:
    if ANNS.exists():
        return json.loads(ANNS.read_text(encoding="utf-8"))
    out, page = [], 1
    while True:
        r = requests.get(ANN_URL, params=dict(
            sr=-1, page_size=100, page_index=page, ann_type="A",
            client_source="web", f_node=0, s_node=0), headers=H, timeout=15).json()
        d = r.get("data") or {}
        lst = d.get("list") or []
        if not lst:
            break
        for it in lst:
            nd = (it.get("notice_date") or "")[:10]
            if nd < WINDOW_START:
                ANNS.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
                return out
            if nd <= WINDOW_END:
                codes = it.get("codes") or []
                if codes:
                    c = codes[0]
                    out.append(dict(
                        date=nd, title=it.get("title", ""),
                        stock_code=c.get("stock_code", ""),
                        short_name=c.get("short_name", ""),
                        art_code=it.get("art_code"),
                    ))
        page += 1
        if page % 10 == 0:
            print(f"  page {page}, collected {len(out)}")
        time.sleep(0.25)
        if page > 400:
            break
    ANNS.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def anonymize(title: str, name: str, code: str) -> str:
    t = title
    if name:
        t = t.replace(name, "某公司")
    # 抹掉可能出现的 6 位股票代码
    t = __import__("re").sub(r"\b\d{6}\b", "XXXXXX", t)
    return t.strip()


def llm_score(text: str) -> int:
    key = hashlib.md5(text.encode("utf-8")).hexdigest()
    cache = json.loads(SCORES.read_text(encoding="utf-8")) if SCORES.exists() else {}
    if key in cache:
        return cache[key]
    prompt = (
        "你是A股公告情绪分析器。只根据公告标题，判断对该公司股价的影响，"
        "输出一个整数：-2 明显利空，-1 偏空，0 中性，1 偏多，2 明显利多。\n"
        f"公告标题：{text}\n"
        "只输出一个整数，不要解释。"
    )
    v = 0
    for _ in range(3):
        try:
            r = requests.post(OLLAMA, json=dict(
                model=MODEL, prompt=prompt, stream=False, keep_alive="30m",
                options=dict(temperature=0)), timeout=180)
            resp = r.json().get("response", "").strip()
            m = __import__("re").search(r"-?[0-2]\b", resp)
            if m:
                v = int(m.group())
                v = max(-2, min(2, v))
                break
            # 空/无数字：退避重试
            time.sleep(3)
        except Exception:
            time.sleep(3)
    cache[key] = v
    SCORES.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return v


def symbol_of(code: str) -> str:
    return ("sh" if code.startswith("6") else "sz") + code


def fwd_excess(code: str, d: str, horizon: int, index_open, index_dates) -> float | None:
    """公告日 d 之后，未来 horizon 个交易日的 open-to-open 超额收益。"""
    from fetch import fetch_kline
    df = fetch_kline(symbol_of(code), n=640)
    if df is None or len(df) < 40:
        return None
    dates = df["date"].values.astype("datetime64[D]")
    op = df["open"].to_numpy(float)
    dt = np.datetime64(d)
    i = int(np.searchsorted(dates, dt, side="right"))
    if i + horizon >= len(dates):
        return None
    stock_ret = op[i + horizon] / op[i] - 1
    j = int(np.searchsorted(index_dates, dt, side="right"))
    if j + horizon >= len(index_dates):
        return None
    idx_ret = index_open[j + horizon] / index_open[j] - 1
    return float(stock_ret - idx_ret)


def load_index():
    from fetch import fetch_kline
    idx = fetch_kline("sh000300", n=640)
    return idx["open"].to_numpy(float), idx["date"].values.astype("datetime64[D]")


def is_directional(title: str) -> bool:
    keys = ("减持", "增持", "回购", "中标", "预增", "预减", "预亏", "立案",
            "退市", "重组", "收购", "停牌", "异常波动", "重大合同", "诉讼",
            "质押", "解禁", "定增", "处罚", "警示")
    return any(k in title for k in keys)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-only", action="store_true")
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--directional", action="store_true", help="只取方向性公告（减持/中标/回购等）")
    args = ap.parse_args()

    anns = fetch_anns()
    print(f"announcements in window: {len(anns)}")

    if args.fetch_only:
        # 去重：每只每天保留一条，控制规模
        seen, slim = set(), []
        for a in anns:
            k = (a["stock_code"], a["date"])
            if k in seen:
                continue
            seen.add(k)
            slim.append(a)
        print("after dedup:", len(slim))
        return

    # 打匿名 + 评分
    seen, slim = set(), []
    for a in anns:
        k = (a["stock_code"], a["date"])
        if k in seen:
            continue
        seen.add(k)
        if args.directional and not is_directional(a["title"]):
            continue
        slim.append(a)
    rng = np.random.default_rng(1)
    idx = rng.choice(len(slim), size=min(args.limit, len(slim)), replace=False)
    slim = [slim[i] for i in idx]
    print(f"scoring {len(slim)} items with {MODEL}")

    if args.score or args.report:
        if args.score:
            t0 = time.time()
            # 串行：Ollama 单模型并发会互相拖慢；串行 + keep_alive 最稳
            for i, a in enumerate(slim, 1):
                a["sentiment"] = llm_score(anonymize(a["title"], a["short_name"], a["stock_code"]))
                if i % 10 == 0:
                    print(f"  scored {i}/{len(slim)} in {time.time()-t0:.0f}s", flush=True)
        else:
            cache = json.loads(SCORES.read_text(encoding="utf-8")) if SCORES.exists() else {}
            for a in slim:
                key = hashlib.md5(anonymize(a["title"], a["short_name"], a["stock_code"]).encode()).hexdigest()
                a["sentiment"] = cache.get(key, 0)
            print("loaded cached scores")

    # report
    idx_open, idx_dates = load_index()
    rows = []
    for a in slim:
        if "sentiment" not in a:
            continue
        f5 = fwd_excess(a["stock_code"], a["date"], 5, idx_open, idx_dates)
        f10 = fwd_excess(a["stock_code"], a["date"], 10, idx_open, idx_dates)
        rows.append(dict(sentiment=a["sentiment"], fwd5=f5, fwd10=f10,
                         code=a["stock_code"], date=a["date"], title=a["title"][:40]))
    df = pd.DataFrame(rows)
    df = df.dropna(subset=["fwd5", "fwd10"])
    print(f"scored with forward returns: {len(df)}")

    res = {}
    for h in ["fwd5", "fwd10"]:
        x = df["sentiment"].astype(float)
        y = df[h]
        rho, p = stats.spearmanr(x, y)
        t = rho * np.sqrt((len(df) - 2) / (1 - rho ** 2)) if abs(rho) < 1 else float("inf")
        buckets = {s: y[x == s].mean() for s in sorted(df["sentiment"].unique())}
        # 随机对照
        rng = np.random.default_rng(0)
        null = []
        for _ in range(1000):
            null.append(stats.spearmanr(rng.permutation(x), y).statistic)
        null = np.array(null)
        res[h] = dict(
            n=int(len(df)), rho=round(float(rho), 4), p=round(float(p), 4),
            t=round(float(t), 2),
            bucket_mean={int(k): round(float(v), 4) for k, v in buckets.items()},
            random_null_mean=round(float(null.mean()), 4),
            random_null_std=round(float(null.std()), 4),
            pct_null_beyond=round(float((np.abs(null) >= abs(rho)).mean()), 4),
        )
        print(h, res[h])

    (OUT / "results3.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", OUT / "results3.json")


if __name__ == "__main__":
    main()
