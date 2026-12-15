"""被动配置助手的领域模型。

纯数据 + 纯函数，不碰网络与数据库（这是整个系统的唯一主接缝）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

CASH = "cash"                      # 保留符号：现金作为平衡项，不对它下单
ASSET_CLASSES = ("equity", "bond", "cash")
TIERS = ("core", "satellite")


@dataclass(frozen=True)
class Instrument:
    """一个可投资标的的静态属性。"""
    symbol: str
    name: str
    asset_class: str = "equity"    # equity / bond / cash
    tier: str = "core"             # core / satellite


@dataclass(frozen=True)
class TargetWeight:
    """目标配置里一项的权重（0..1）。"""
    symbol: str
    weight: float


@dataclass(frozen=True)
class Violation:
    """一条结构化违规。渲染成中文是 report 的事，不是模型的事。"""
    kind: str
    symbol: str | None = None
    actual: float | None = None
    limit: float | None = None


@dataclass(frozen=True)
class Policy:
    """唯一默认值来源；随 run 快照持久化，供 replay 使用。"""
    threshold: float = 0.05        # 漂移阈值（占总资产）
    min_trade: float = 1000.0      # 最小交易额（元）
    lot: int = 100                 # 一手份额
    cash_tolerance: float = 0.01   # 现金偏离容差（占总资产）
    core_min: float = 0.70         # 核心下限
    sat_max: float = 0.30          # 卫星上限


@dataclass(frozen=True)
class Position:
    symbol: str
    weight: float
    drift: float                    # 实际权重 − 目标权重


@dataclass(frozen=True)
class Order:
    symbol: str
    action: str                     # buy / sell
    value: float                    # 目标差额（元）
    shares: int                     # 按 lot 向下取整后的份额
    filled: float                   # shares × 价格

    def __repr__(self) -> str:
        return (f"Order({self.action} {self.symbol} value={self.value:.0f} "
                f"shares={self.shares})")


@dataclass(frozen=True)
class Plan:
    """一次决策的完整结果：中间态 + 交易 + 诊断。"""
    positions: tuple[Position, ...]
    breaches: tuple[str, ...]       # 漂移超阈值的标的
    orders: tuple[Order, ...]       # 先卖后买
    cash_before: float
    cash_after: float
    violations: tuple[Violation, ...]
    feasible: bool

    @property
    def ok(self) -> bool:
        return self.feasible and not self.violations


@dataclass
class Portfolio:
    """账户事实：现金 + 各标的份额。市值是派生量，由 plan 计算。"""
    cash: float = 0.0
    holdings: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class DcaPlan:
    """定投计划：固定金额、固定周期。"""
    symbol: str
    amount: float
    lot: int = 100
    period: str = "monthly"          # monthly / weekly
    next_date: date | None = None    # 下一个应买日；None 表示未排期
