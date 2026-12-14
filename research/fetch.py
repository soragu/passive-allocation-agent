"""行情取数（新浪 + 腾讯），带缓存与限速。

背景：东财 push2 在连续请求后会直接掐连接（实测），所以研究台改用
- 股票列表 / 流通市值：新浪 Market_Center
- 日线（前复权）  ：腾讯 fqkline
- 指数日线        ：腾讯 fqkline

腾讯 qfqday 返回 [date, open, close, high, low, volume(手)]，没有成交额，
成交额用 volume*100*close 近似（回测里只用于流动性过滤，误差可接受，但要在报告里声明）。
"""
from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

ROOT = Path(__file__).parent
CACHE = ROOT / "cache"
KLINE_DIR = CACHE / "kline"
for d in (CACHE, KLINE_DIR):
    d.mkdir(parents=True, exist_ok=True)

SINA_LIST = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData")
TX_KLINE = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"

_s = requests.Session()
_s.headers.update({"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"})
_s.mount("https://", HTTPAdapter(pool_connections=16, pool_maxsize=16))

_lock, _last = threading.Lock(), [0.0]
MIN_INTERVAL = 0.12


def _throttle() -> None:
    with _lock:
        wait = _last[0] + MIN_INTERVAL - time.time()
        if wait > 0:
            time.sleep(wait + random.uniform(0, 0.03))
        _last[0] = time.time()


def _get(url: str, params: dict | None = None, retries: int = 4):
    last = None
    for i in range(retries):
        _throttle()
        try:
            r = _s.get(url, params=params, timeout=15)
            if r.status_code == 200 and r.text.strip():
                return r
            last = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {str(e)[:60]}"
        time.sleep(1.5 * (2 ** i) + random.uniform(0, 0.3))
    raise RuntimeError(f"{url} -> {last}")


def _clean_types(df: pd.DataFrame) -> pd.DataFrame:
    """object 列能转数值的转数值，其余转字符串，避免 parquet 写入失败。"""
    for c in df.columns:
        if df[c].dtype == object:
            conv = pd.to_numeric(df[c], errors="coerce")
            df[c] = conv if conv.notna().mean() > 0.8 else df[c].astype(str)
    return df


def fetch_universe(force: bool = False) -> pd.DataFrame:
    """全 A 列表（含流通市值、当日成交额）。"""
    f = CACHE / "universe.parquet"
    if f.exists() and not force:
        return pd.read_parquet(f)
    rows, page = [], 1
    while True:
        r = _get(SINA_LIST, dict(page=page, num=100, sort="symbol", asc=1,
                                 node="hs_a", symbol="", _s_r_a="page"))
        try:
            batch = r.json()
        except Exception:  # noqa: BLE001
            break
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    df = pd.DataFrame(rows)
    for c in ["trade", "changepercent", "amount", "nmc", "mktcap", "turnoverratio"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.drop_duplicates("symbol").reset_index(drop=True)
    df = _clean_types(df)
    df.to_parquet(f, index=False)
    print(f"universe saved: {len(df)}")
    return df


def fetch_kline(symbol: str, n: int = 640, force: bool = False) -> pd.DataFrame | None:
    """个股前复权日线。symbol 形如 sh600519。"""
    cc = KLINE_DIR / f"{symbol}.parquet"
    if cc.exists() and not force:
        try:
            return pd.read_parquet(cc)
        except Exception:  # noqa: BLE001
            pass
    r = _get(TX_KLINE, dict(param=f"{symbol},day,,,{n},qfq"))
    j = r.json()
    d = (j.get("data") or {}).get(symbol) or {}
    arr = d.get("qfqday") or d.get("day") or []
    if not arr:
        return None
    df = pd.DataFrame([row[:6] for row in arr],
                      columns=["date", "open", "close", "high", "low", "volume"])
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["date"] = pd.to_datetime(df["date"])
    df["symbol"] = symbol
    df["amount"] = df["volume"] * 100 * df["close"]   # 近似成交额（元）
    df.to_parquet(cc, index=False)
    return df


def fetch_many(symbols: list[str], workers: int = 6, verbose: bool = True) -> dict[str, pd.DataFrame]:
    out, fail, t0 = {}, [], time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_kline, s): s for s in symbols}
        for i, fu in enumerate(as_completed(futs), 1):
            s = futs[fu]
            try:
                df = fu.result()
                if df is not None and len(df):
                    out[s] = df
            except Exception:  # noqa: BLE001
                fail.append(s)
            if verbose and i % 100 == 0:
                print(f"  {i}/{len(symbols)} {time.time()-t0:.0f}s ok={len(out)} fail={len(fail)}")
    if verbose:
        print(f"  done {len(out)} ok / {len(fail)} fail in {time.time()-t0:.0f}s")
    return out


def fetch_index(symbol: str = "sh000300") -> pd.DataFrame:
    cc = KLINE_DIR / f"{symbol}.parquet"
    if cc.exists():
        return pd.read_parquet(cc)
    return fetch_kline(symbol, n=640)


if __name__ == "__main__":
    u = fetch_universe()
    print(u.head(3).to_string())
    idx = fetch_index()
    print("index:", len(idx), idx["date"].max())
    t0 = time.time()
    got = fetch_many(u["symbol"].head(30).tolist(), workers=4)
    print(f"30 symbols in {time.time()-t0:.1f}s -> {len(got)}")
    print(next(iter(got.values())).tail(2).to_string())
