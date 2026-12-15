"""被动配置助手 · portfolio 纯函数包。

对外只有两个入口：plan()（决策）与 dca_shares()（定投）。
"""
from .plan import plan
from .dca import advance, dca_shares, due_plans, is_due

__all__ = ["plan", "dca_shares", "is_due", "advance", "due_plans"]
