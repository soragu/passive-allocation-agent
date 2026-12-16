"""录入页校验与路由测试（假 repo、假可选池，不触网）。

运行：python tests/test_webapp.py
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from portfolio.models import DcaPlan
from webapp.app import HOST, create_app
from webapp.validation import (validate_cash, validate_dca, validate_form,
                               validate_holdings, validate_target)

POOL = {"510300": "沪深300ETF", "510500": "中证500ETF", "510880": "红利ETF"}


class FakeRepo:
    def __init__(self):
        self.cash = 10000.0
        self.target = [
            dict(symbol="510300", name="沪深300ETF", asset_class="equity",
                 tier="core", weight=0.6),
            dict(symbol="510500", name="中证500ETF", asset_class="equity",
                 tier="core", weight=0.3),
            dict(symbol="cash", name="现金", asset_class="cash",
                 tier="core", weight=0.1),
        ]
        self.holdings = {"510300": 3000}
        self.dca = [DcaPlan("510300", 2000, lot=100, period="monthly",
                            next_date=date(2026, 12, 20))]
        self.saved = None

    def load_inputs(self):
        return self.cash, list(self.target), dict(self.holdings)

    def list_dca(self):
        return list(self.dca)

    def save_inputs(self, cash, target, holdings):
        self.saved = (cash, target, holdings)
        self.cash, self.target, self.holdings = cash, target, holdings

    def delete_dca(self, symbol):
        self.dca = [p for p in self.dca if p.symbol != symbol]

    def upsert_dca(self, plan):
        self.dca = [p for p in self.dca if p.symbol != plan.symbol] + [plan]


def _post_data(**over):
    data = {
        "cash": "10000",
        "h_symbol": ["510300"], "h_shares": ["3000"],
        "t_symbol": ["510300", "510500", "cash"],
        "t_weight": ["0.6", "0.3", "0.1"],
        "t_class": ["equity", "equity", "cash"],
        "t_tier": ["core", "core", "core"],
        "d_symbol": ["510300"], "d_amount": ["2000"], "d_period": ["monthly"],
        "d_lot": ["100"], "d_next": ["2026-12-20"],
    }
    data.update(over)
    return data


def test_cash_validation():
    assert validate_cash("100")[0] == 100.0
    assert validate_cash("-1")[1]
    assert validate_cash("abc")[1]
    assert validate_cash("")[1]


def test_holdings_validation():
    ok, errors = validate_holdings(
        [dict(symbol="510300", shares="3000")], POOL)
    assert errors == [] and ok == {"510300": 3000}
    ok, errors = validate_holdings(
        [dict(symbol="510300", shares="150")], POOL)
    assert any("整数倍" in e for e in errors)
    ok, errors = validate_holdings(
        [dict(symbol="999999", shares="100")], POOL)
    assert any("不在可选池内" in e for e in errors)
    ok, errors = validate_holdings(
        [dict(symbol="510300", shares="-100")], POOL)
    assert any("不能为负" in e for e in errors)


def test_target_validation():
    rows = [
        dict(symbol="510300", weight="0.6", asset_class="equity", tier="core"),
        dict(symbol="cash", weight="0.4", asset_class="cash", tier="core"),
    ]
    out, errors = validate_target(rows, POOL)
    assert errors == [] and len(out) == 2
    _, errors = validate_target(
        [dict(symbol="510300", weight="0.5", asset_class="equity", tier="core")],
        POOL)
    assert any("权重合计" in e for e in errors)
    _, errors = validate_target(
        [dict(symbol="999999", weight="1.0", asset_class="equity", tier="core")],
        POOL)
    assert any("不在可选池内" in e for e in errors)


def test_dca_validation():
    rows = [dict(symbol="510300", amount="2000", period="monthly",
                 lot="100", next_date="2026-12-20")]
    out, errors = validate_dca(rows, POOL)
    assert errors == [] and out[0]["next_date"] == date(2026, 12, 20)
    _, errors = validate_dca(
        [dict(symbol="510300", amount="2000", period="monthly",
              lot="50", next_date="")], POOL)
    assert any("100" in e for e in errors)
    _, errors = validate_dca(
        [dict(symbol="510300", amount="2000", period="monthly",
              lot="100", next_date="2026/12/20")], POOL)
    assert any("YYYY-MM-DD" in e for e in errors)


def test_validate_form_ok():
    state, errors = validate_form(
        dict(cash="10000",
             holdings=[dict(symbol="510300", shares="3000")],
             target=[
                 dict(symbol="510300", weight="0.6", asset_class="equity", tier="core"),
                 dict(symbol="cash", weight="0.4", asset_class="cash", tier="core"),
             ],
             dca=[dict(symbol="510300", amount="2000", period="monthly",
                       lot="100", next_date="2026-12-20")]),
        POOL)
    assert errors == []
    assert state["cash"] == 10000.0
    assert state["holdings"] == {"510300": 3000}
    assert state["target"][0]["name"] == "沪深300ETF"


def test_host_is_loopback_only():
    assert HOST == "127.0.0.1"


def test_get_index():
    app = create_app(FakeRepo(), get_pool=lambda: POOL)
    r = app.test_client().get("/")
    assert r.status_code == 200
    assert "本机录入" in r.get_data(as_text=True)
    assert "可用现金" in r.get_data(as_text=True)


def test_post_valid_saves():
    repo = FakeRepo()
    app = create_app(repo, get_pool=lambda: POOL)
    r = app.test_client().post("/save", data=_post_data())
    assert r.status_code == 303
    assert "saved=1" in r.headers["Location"]
    assert repo.saved is not None
    cash, target, holdings = repo.saved
    assert cash == 10000.0
    assert holdings == {"510300": 3000}
    assert [t["symbol"] for t in target] == ["510300", "510500", "cash"]


def test_post_invalid_weights_rejected():
    repo = FakeRepo()
    app = create_app(repo, get_pool=lambda: POOL)
    r = app.test_client().post(
        "/save", data=_post_data(t_weight=["0.6", "0.2", "0.1"]))
    assert r.status_code == 400
    assert "权重合计" in r.get_data(as_text=True)
    assert repo.saved is None


def test_post_invalid_shares_rejected():
    repo = FakeRepo()
    app = create_app(repo, get_pool=lambda: POOL)
    r = app.test_client().post(
        "/save", data=_post_data(h_shares=["150"]))
    assert r.status_code == 400
    assert "整数倍" in r.get_data(as_text=True)
    assert repo.saved is None


def test_post_unknown_code_rejected():
    repo = FakeRepo()
    app = create_app(repo, get_pool=lambda: POOL)
    r = app.test_client().post(
        "/save", data=_post_data(h_symbol=["999999"]))
    assert r.status_code == 400
    assert "不在可选池内" in r.get_data(as_text=True)
    assert repo.saved is None


def test_post_negative_cash_rejected():
    repo = FakeRepo()
    app = create_app(repo, get_pool=lambda: POOL)
    r = app.test_client().post("/save", data=_post_data(cash="-5"))
    assert r.status_code == 400
    assert "不能为负" in r.get_data(as_text=True)
    assert repo.saved is None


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
