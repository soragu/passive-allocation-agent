"""#19 估值自选：分类校验、增删、仅参考（不参与计划）、估值配置补两个红利指数。

运行：python tests/test_watchlist.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import yaml  # noqa: E402

from fundpool import FundInfo, validate_watch  # noqa: E402
from webapp.app import create_app  # noqa: E402

CATALOG = {
    "510300": FundInfo("510300", "沪深300ETF华泰柏瑞", "指数型-股票", "etf"),
    "512100": FundInfo("512100", "中证1000增强ETF", "指数型-股票", "etf"),
    "518880": FundInfo("518880", "黄金ETF华安", "指数型-其他", "etf"),
    "510880": FundInfo("510880", "红利ETF华泰柏瑞", "指数型-股票", "etf"),
    "511010": FundInfo("511010", "国债ETF", "指数型-固收", "etf"),
    "000999": FundInfo("000999", "易方达纯债债券A", "债券型-长债", "otc"),
    "513180": FundInfo("513180", "恒生科技ETF华夏", "指数型-海外股票", "etf"),
}


def test_validate_watch_categories():
    ok, err = validate_watch("510300", "equity", CATALOG)
    assert err is None and ok["name"] == "沪深300ETF华泰柏瑞"
    assert validate_watch("512100", "equity", CATALOG)[1] is not None     # 增强
    assert validate_watch("518880", "equity", CATALOG)[1] is not None
    assert validate_watch("518880", "gold", CATALOG)[1] is None
    assert validate_watch("510880", "dividend", CATALOG)[1] is None
    assert validate_watch("511010", "bond", CATALOG)[1] is None
    assert validate_watch("000999", "bond", CATALOG)[1] is None
    assert validate_watch("513180", "equity", CATALOG)[1] is None
    assert "不存在于基金池" in validate_watch("000000", "equity", CATALOG)[1]
    assert "分类非法" in validate_watch("510300", "other", CATALOG)[1]


class FakeRepo:
    def __init__(self):
        self.watch = []

    def latest_plan(self):
        return None

    def watchlist(self):
        return [dict(w) for w in self.watch]

    def add_watch(self, code, name, category):
        if any(w["code"] == code for w in self.watch):
            raise ValueError("该基金已在自选中")
        self.watch.append(dict(code=code, name=name, category=category,
                               added_at="2026-12-18"))

    def remove_watch(self, code):
        self.watch = [w for w in self.watch if w["code"] != code]
        return 1


def _client():
    repo = FakeRepo()
    app = create_app(
        repo,
        valuation_provider=lambda: {"data_date": None, "groups": [], "errors": []},
        catalog_provider=lambda: CATALOG,
        market_provider=lambda funds: {})
    return app.test_client(), repo


def test_add_list_remove_and_duplicate():
    client, repo = _client()
    page = client.get("/valuation").get_data(as_text=True)
    assert "自选（仅参考，不影响计划）" in page and "暂无自选" in page

    r = client.post("/valuation/watchlist", data={
        "action": "add", "code": "518880", "category": "gold"})
    assert r.status_code == 302
    page = client.get("/valuation").get_data(as_text=True)
    assert "518880" in page and "黄金ETF华安" in page and "黄金 ETF" in page
    assert "暂无自选" not in page

    r = client.post("/valuation/watchlist", data={
        "action": "add", "code": "518880", "category": "gold"})
    assert r.status_code == 400 and "已在自选中" in r.get_data(as_text=True)

    r = client.post("/valuation/watchlist", data={
        "action": "remove", "code": "518880"})
    assert r.status_code == 302 and repo.watch == []
    assert "暂无自选" in client.get("/valuation").get_data(as_text=True)


def test_add_rejects_wrong_category_and_unknown():
    client, repo = _client()
    r = client.post("/valuation/watchlist", data={
        "action": "add", "code": "512100", "category": "equity"})
    assert r.status_code == 400 and "不符合" in r.get_data(as_text=True)
    r = client.post("/valuation/watchlist", data={
        "action": "add", "code": "000000", "category": "equity"})
    assert r.status_code == 400 and "不存在于基金池" in r.get_data(as_text=True)
    assert repo.watch == []


def test_watchlist_does_not_affect_plan():
    client, repo = _client()
    client.post("/valuation/watchlist", data={
        "action": "add", "code": "518880", "category": "gold"})
    assert repo.watch
    r = client.get("/plan/new")
    assert r.status_code == 200
    assert "518880" not in r.get_data(as_text=True)   # 自选不会被带入计划向导


def test_valuation_config_has_two_dividend_indices():
    root = Path(__file__).resolve().parents[1]
    cfg = yaml.safe_load((root / "config" / "settings.yaml").read_text(encoding="utf-8"))
    codes = {i["code"] for i in cfg["valuation"]["indices"]}
    assert {"SH000825", "SH000821"} <= codes
    by = {i["code"]: i for i in cfg["valuation"]["indices"]}
    assert by["GOLD"]["group"] == "黄金"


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
