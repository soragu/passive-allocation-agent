"""plan() 的行为测试：只断言对外可见的结论，不碰内部实现。

运行：python tests/test_portfolio.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from portfolio.models import (CASH, DcaPlan, Instrument, Policy, Portfolio,
                              TargetWeight)
from portfolio.plan import plan
from portfolio.dca import dca_shares

INST = {
    "A": Instrument("A", "标的A", asset_class="equity", tier="core"),
    "B": Instrument("B", "标的B", asset_class="bond", tier="core"),
    CASH: Instrument(CASH, "现金", asset_class="cash", tier="core"),
    "S": Instrument("S", "卫星", asset_class="equity", tier="satellite"),
}
TARGET = [TargetWeight("A", 0.60), TargetWeight("B", 0.30), TargetWeight(CASH, 0.10)]
PRICES = {"A": 4.0, "B": 2.0}


def _pf(cash=10000.0):
    # A=70000, B=20000, cash=10000 → total 100000
    return Portfolio(cash=cash, holdings={"A": 17500, "B": 10000})


def _kinds(p):
    return {v.kind for v in p.violations}


# ---------------------------------------------------------------- 回归：未跟踪持仓
def test_untracked_holding_is_rejected():
    """账户里出现目标之外的持仓 → 拒绝出计划（今天会静默稀释并给出买不起的单）。"""
    pf = Portfolio(cash=10000, holdings={"A": 17500, "B": 10000, "C": 5000})
    p = plan(pf, TARGET, PRICES, INST)
    assert "untracked_holding" in _kinds(p), p.violations
    assert p.orders == ()
    assert p.feasible is False


def test_untracked_holding_does_not_dilute_weights():
    """没有违规时，权重必须合计 1（旧实现只算 target，合计 0.667）。"""
    p = plan(_pf(), TARGET, PRICES, INST)
    assert abs(sum(x.weight for x in p.positions) - 1.0) < 1e-9


# ---------------------------------------------------------------- 校验
def test_target_weights_must_sum_to_100():
    bad = [TargetWeight("A", 0.60), TargetWeight("B", 0.30)]  # 缺现金
    p = plan(_pf(), bad, PRICES, INST)
    assert "weights_not_100" in _kinds(p)
    assert p.orders == ()


def test_missing_price_is_rejected():
    p = plan(_pf(), TARGET, {"A": 4.0}, INST)
    assert "missing_price" in _kinds(p)
    assert p.orders == ()


def test_core_satellite_bounds():
    t = [TargetWeight("A", 0.30), TargetWeight("B", 0.20),
         TargetWeight(CASH, 0.10), TargetWeight("S", 0.40)]
    p = plan(_pf(), t, PRICES, INST)
    assert "core_below_min" in _kinds(p)
    assert "satellite_above_max" in _kinds(p)


# ---------------------------------------------------------------- 权重 / 漂移
def test_drift_sign():
    p = plan(_pf(), TARGET, PRICES, INST)
    d = {x.symbol: x.drift for x in p.positions}
    assert abs(d["A"] - 0.10) < 1e-9      # A 70% vs 目标 60%
    assert abs(d["B"] + 0.10) < 1e-9


def test_orders_are_sells_before_buys():
    p = plan(_pf(), TARGET, PRICES, INST)
    actions = [o.action for o in p.orders]
    assert actions == ["sell", "buy"], actions
    sell = next(o for o in p.orders if o.action == "sell")
    buy = next(o for o in p.orders if o.action == "buy")
    assert sell.symbol == "A" and sell.shares == 2500      # 10000 / 4
    assert buy.symbol == "B" and buy.shares == 5000        # 10000 / 2


# ---------------------------------------------------------------- 执行约束
def test_min_trade_filters_small_gaps():
    pf = Portfolio(cash=10000, holdings={"A": 16500, "B": 12000})  # 6000 gap
    p = plan(pf, TARGET, PRICES, INST, Policy(min_trade=10000))
    assert p.orders == ()


def test_lot_rounding_and_filled_value():
    pf = Portfolio(cash=10000, holdings={"A": 17500, "B": 10000})
    p = plan(pf, TARGET, {"A": 3.0, "B": 2.0}, INST)
    for o in p.orders:
        assert o.shares % 100 == 0
        assert abs(o.filled - o.shares * (3.0 if o.symbol == "A" else 2.0)) < 1e-9


def test_cash_after_is_accounted():
    p = plan(_pf(), TARGET, PRICES, INST)
    sells = sum(o.filled for o in p.orders if o.action == "sell")
    buys = sum(o.filled for o in p.orders if o.action == "buy")
    assert abs(p.cash_after - (p.cash_before + sells - buys)) < 1e-6
    assert p.cash_after >= 0


# ---------------------------------------------------------------- 定投
def test_dca_lot_rounding():
    o = dca_shares(DcaPlan("A", 1000, 100), 4.0)
    assert o.shares == 200            # floor(1000/4/100)=2 手
    assert o.filled == 800.0


def test_dca_buys_more_when_cheaper():
    """低位多买：平均成本低于均价（原 dca_series 的逻辑移进测试，不再住 src）。"""
    plan_ = DcaPlan("A", 1000, 100)
    prices = [4.0, 2.0, 1.0]
    orders = [dca_shares(plan_, p) for p in prices]
    shares = sum(o.shares for o in orders)
    cost = sum(o.filled for o in orders)
    assert shares == 1700
    assert cost / shares < sum(prices) / len(prices)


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
