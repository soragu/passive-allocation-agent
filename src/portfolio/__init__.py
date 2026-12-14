"""被动配置助手 · portfolio 纯函数包。

对外只有两个入口：plan()（决策）与 dca_shares()（定投）。
"""
from .plan import plan
from .dca import dca_shares

__all__ = ["plan", "dca_shares"]
