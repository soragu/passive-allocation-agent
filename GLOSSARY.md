# GLOSSARY

> 领域词给业务命名，架构词给结构命名。改代码前先对词。

## 领域词

| 词 | 定义 | 代码位置 |
|---|---|---|
| 目标配置 | 每个标的的目标权重，合计必须 100% | `TargetWeight` / `TARGET_ALLOC` |
| 漂移 | 实际权重 − 目标权重 | `Plan.positions[].drift` |
| 再平衡 | 卖超配、买低配，使权重回到目标 | `plan()` 产出的 `orders` |
| 核心 / 卫星 | 宽基为主（core）/ 行业主题为辅（satellite） | `Instrument.tier` |
| 现金平衡项 | 现金不是可交易标的：它是交易后的剩余，必须 ≥0，且与目标现金的偏离在容差内 | `Plan.cash_after` / `Plan.feasible` |
| 未跟踪持仓 | 账户里有、但目标配置里没有的标的。属于配置错误，必须拒绝，不能静默稀释 | `plan()` 的 `violations` |
| 定投 | 固定金额、固定周期买入，不择时 | `dca_shares` / `DCA_PLAN` |
| 执行落差 | 建议的交易 vs 实际执行（是否成交、成交价、滑点） | `EXECUTION_LOG` |
| 估值分位 | 指数 PE/PB 在样本期内的历史百分位（0~1，越大越贵）；综合分位 = PE/PB 分位平均；只做信息展示，不参与决策 | 已评审提案：`docs/index-valuation-page.md` |
| 一轮（Round） | 策略周期：从首次建仓到该轮股票桶仓位清零；清零后重新计基准价 | 待评审提案：`docs/strategy-rules.md` |
| 基准价 P0 | 一轮的首次建仓价；金字塔档位与目标止盈的相对基准 | 待评审提案：`docs/strategy-rules.md` |
| 原始仓位 S0 | 本轮首次买入份额 + 周定投买入份额；止盈按它的比例卖 | 待评审提案：`docs/strategy-rules.md` |
| 金字塔档位 | 相对 P0 的 -8%/-16%/-24%/-32%/-40%，对应买 1/2/3/2/2 份 | 待评审提案：`docs/strategy-rules.md` |
| fail-closed | 校验不通过就拒绝产出，而不是降级产出 | `plan()` 遇到 critical violation 即不出 `orders` |
| 幂等 | 同一 run 重复执行，结果与推送都不重复 | `run_id` / `push_id` |

## 架构词

| 词 | 定义 | 本仓库对应 |
|---|---|---|
| module | 一组对外只暴露窄 interface 的实现 | `src/portfolio` |
| interface | 调用方看到的那一层，同时就是测试面 | `plan()` 的签名 |
| depth | interface 窄、implementation 厚 | `plan()` 吸收了权重、漂移、校验、排序 |
| seam | 可替换实现的接点 | `datasource`（待建） |
| adapter | 接在 seam 后面的具体实现 | `TencentAdapter` / `EastmoneyAdapter` |
| leverage | 一次改动能影响多少调用方 | 改 `plan()` 即改所有入口 |
| locality | 相关的东西住在一起 | 账户对账与现金可行性同在 `plan()` |
| 决策入口 | 本系统唯一的对外决策函数 | `plan(portfolio, target, prices, instruments, policy)` |

## 已定接口（B 落地后）

- `Portfolio(cash, holdings={symbol: shares})`
- `plan(portfolio, target, prices, instruments, policy) -> Plan`
- `Plan{positions[], breaches[], orders[], cash_before, cash_after, violations[], feasible}`
- `Policy(threshold, min_trade, lot, cash_tolerance, core_min, sat_max)`
- `Violation(kind, symbol, actual, limit)`
- `CASH = "cash"`：保留符号；校验会断言没有真实 ETF 占用它
