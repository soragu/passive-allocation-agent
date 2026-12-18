# 定投计划与策略引擎 · 实施规格

| 项 | 内容 |
|---|---|
| 日期 | 2026-12-18 |
| 状态 | 已定稿（已拆票：本地 tracker 11–19，见「Further Notes」） |
| 来源 | 2026-12-18 对话中全部已确认决策；实施范围 #11–#14 |

## Problem Statement

我有一套必须严格执行的指数基金定投策略：

- 组合 **40% 偏股指数基金 + 10% 黄金 ETF + 50% 债券或红利**；桶内等权，每只标的独立。
- **金字塔定投**：以本轮首次建仓价为基准，-8% / -16% / -24% / -32% / -40% 分别买 1 / 2 / 3 / 2 / 2 份；一天跌穿多档则全买；同一轮内每档只触发一次；一轮从首次建仓到该轮仓位清零。
- **周小额定投**：月闲置资金 ÷ 4 = 每周金额，等分给偏股基金；低估开始、高估暂停。
- **止盈**：目标止盈（盈利 +30% 卖原始仓位 50%，之后以上一次触发价为基准每涨 5% 卖 10%）与估值止盈（综合分位 ≥70% 卖 20%，之后每涨 5% 卖 10%）；两套**先到先执行**，同一天都首次满足时目标止盈优先。
- **手动再平衡**：按总资产 40/10/50，由我主动触发，应用先展示「平衡后的资金分布」再让我二次确认。
- 需要计划页：计划向导、开始/暂停/结束、每笔成交单独确认后自动记账、每日条件触发推送。

但应用已经按「除估值页外旧功能全删重做」清理：旧录入页、目标配置、漂移再平衡、定投计划、报告、replay、台账都没了，只剩宽基估值页。当前没有任何入口能配置或执行这套策略；我只能手动算，无法做到「严格执行」。

## Solution

建立一个本机的「定投计划」页面和一个纯规则引擎：

- 向导：开始定投计划 → 选基（默认 40/10/50，桶内等权）→ 月闲置资金（÷4 = 周额）→ 开始条件（低估）→ 计划总资金 T → 确认（列出每只基金初始买入金额、定投周期和金额）。
- 计划开始后：偏股基金各自独立按金字塔、目标/估值止盈、周定投给出买卖建议；黄金/债券/红利在计划开始时按目标买满。
- 每个交易日收盘后检查一次；有新触发时聚合推送到微信。每笔建议在计划页逐笔确认（可改实际成交价/份额），确认后自动更新现金和持仓。
- 计划可暂停、结束、重新开始；可随时手动再平衡到总资产的 40/10/50（先看平衡后分布，二次确认）。估值页保留，并新增仅作参考的自选（按分类校验，不影响计划）。

## User Stories

1. As an investor, I want to see a 「开始定投计划」 entry when there is no plan, so that I can start a new plan without any pre-filled 计划总资金 or 自选池.
2. As an investor, I want to choose multiple 偏股指数基金, 黄金 ETF, and 债券/红利 funds for each bucket, with default 40/10/50 bucket weights and equal weight inside each bucket, so that the plan mirrors my asset allocation.
3. As an investor, I want to add funds by code/search and have each one validated against its bucket's classification (偏股指数基金 / 黄金 ETF / 债券或红利), so that the plan only contains valid instruments.
4. As an investor, I want a clear rejection reason when a code is invalid, duplicated, or not in the chosen bucket, so that I can fix it immediately.
5. As an investor, I want to enter my monthly idle amount (e.g. 2000) and have it turned into 500/week, split equally among my equity funds, so that my weekly DCA is automatic.
6. As an investor, I want to set the start condition as 「综合分位 ≤30%（低估）」 applied per equity fund, so that each fund only begins when it is low-valued.
7. As an investor, I want to set a fixed plan total capital T in a step before confirmation, so that unit sizes and initial buy amounts are known.
8. As an investor, I want the confirmation step to list each fund's initial buy amount, weekly DCA cycle and amount, so that I know exactly what the plan will do.
9. As an investor, I want gold and bond/dividend bought to target at plan start, so that only the equity bucket is staged by drawdown.
10. As an investor, I want each equity fund's first buy (1 unit) to occur only when its index is low-valued, with P0 = actual fill price, so that rounds start at a defined anchor.
11. As an investor, I want each equity fund to run an independent round with its own P0, S0, triggered levels and take-profit rule, so that one fund's moves don't change another's.
12. As an investor, I want buy suggestions at -8/-16/-24/-32/-40% from P0 for 1/2/3/2/2 units, so that the pyramid is executed exactly.
13. As an investor, I want all crossed levels to be suggested when price gaps through several in one day, so that no level is skipped.
14. As an investor, I want each level suggested at most once per round, so that repeated triggers don't over-buy.
15. As an investor, I want a buy suggestion skipped when the amount doesn't reach one board lot, with the remainder kept in cash, so that I'm never asked to buy an impossible quantity.
16. As an investor, I want weekly DCA suggestions only after a fund's round has started and only while its valuation is not high, resuming after it falls, so that DCA follows the valuation discipline.
17. As an investor, I want target take-profit suggestions at +30% from P0 (sell 50% of S0), then each +5% above the last trigger price (sell 10% of S0), so that profit-taking is mechanical.
18. As an investor, I want valuation take-profit suggestions at 综合分位 ≥70% (sell 20% of S0), then each +5% above the last trigger price (sell 10% of S0), so that overvaluation is also mechanical.
19. As an investor, I want only the first take-profit rule to become active for a round, with target take-profit winning a same-day tie, so that the two rules never fight.
20. As an investor, I want S0 frozen at the first take-profit trigger including weekly DCA shares, so that sell percentages are stable for the rest of the round.
21. As an investor, I want exchange-traded ETF sells rounded down to 100-share lots and OTC funds in fractional shares, so that quantities are executable.
22. As an investor, I want a round to end only when that fund's holding reaches zero, and to require a new low-valuation signal for the next round.
23. As an investor, I want to see every pending suggestion with its reason, price and amount on the plan page, so that I know why I'm being asked to trade.
24. As an investor, I want to confirm each suggestion individually with the actual fill price and shares (or skip it), so that my real account is recorded accurately.
25. As an investor, I want the app to reject a buy confirmation I cannot fund with available cash, so that the account never goes negative.
26. As an investor, I want confirmed and skipped trades kept in a trade history, so that I can review what the rules asked for and what I did.
27. As an investor, I want a 手动再平衡 button that computes 40/10/50 of current total assets, shows the post-rebalance distribution and proposed trades, and needs a second confirmation, so that rebalancing stays my decision.
28. As an investor, I want manual rebalancing to end all active rounds, so that a deliberate rebalance resets the drawdown anchors.
29. As an investor, I want to pause the plan (no new signals or push) and resume later, so that I can suspend it temporarily.
30. As an investor, I want to end the plan while keeping holdings, and be able to start a new plan later (with a new T), so that ending is not destructive.
31. As an investor, I want T to be immutable once the plan is created, so that unit sizes cannot silently change.
32. As an investor, I want push notifications only on days when new suggestions are created, aggregated into one message, so that quiet days produce no noise.
33. As an investor, I want the app to fail closed per fund when its price or valuation is missing or stale, showing an error on the plan page and not suggesting a trade, so that bad data never triggers orders.
34. As an investor, I want all signals to be idempotent — re-running the same day never duplicates suggestions or levels, so that reruns and retries are safe.
35. As an investor, I want the plan page to show per-fund state (round, P0, S0, take-profit rule, triggered levels, next DCA date, valuation), so that I can audit the strategy.
36. As an investor, I want the valuation page to let me add/remove watchlist funds per category with validation, clearly labeled as reference-only, so that it never affects my plan.
37. As an investor, I want 000825 and 000821 to appear as 「暂无估值」 rather than errors, so that my 红利 list is complete.
38. As an investor, I want the plan page and valuation page to link to each other, and the plan page to be available only on 127.0.0.1 with no login, so that I can move between them easily and privately.
39. As an investor, I want ended plans to remain readable in read-only mode, so that I can look back without editing them.
40. As an investor, I want no automatic rebalancing at all, so that the only rebalance action is one I trigger.

## Implementation Decisions

### A. 范围与边界

- 应用只产出买卖建议；实际下单由用户完成，不接自动交易。
- 频率为**日频**：每个交易日收盘后检查一次；不做盘中触发。
- **单计划**：同一时间只允许一个未结束（active / paused）计划；已结束计划只读保留。
- 账户沿用现有的 `ACCOUNT` 与 `HOLDINGS` 两张表作为唯一账户；计划页只能通过「成交确认」修改它们。
- 本机 Web（127.0.0.1），无登录、无多用户；旧录入页与旧功能已被清理，不再恢复。
- 同一基金同一天可能同时出现卖出与买入建议（例如目标止盈与周定投同时满足）；计划页**卖出建议排在买入前**，由用户逐笔处理。

> 以上两条为对已知决策的补充实现约定：日频、单计划、卖出在前。

### B. 策略规则（必须与已确认决策一致）

**资金与单位**

- `T` = 固定的计划总资金；创建后不可改（要改只能结束计划重建）。
- 桶权重：偏股指数基金 40%、黄金 ETF 10%、债券/红利 50%（向导中默认显示，可调整，合计必须 = 1）。
- 桶内等权：N 只偏股基金 → 每只占 `0.40 × T / N`；每只再分 10 份，**每份 `U = 0.40 × T / N / 10`**。
- 黄金：`0.10 × T / G`（G 只）；债券/红利：`0.50 × T / D`（D 只）。系统不设债/红利内部比例，由用户选基决定；桶内等权。

**计划开始与初始买入**

- 计划确认即进入 active，并生成：黄金桶与债券/红利桶的**买满**建议（按各自目标金额等分到每只基金，一次性）。
- 每只偏股基金**各自**在对应指数综合分位 ≤ 开始阈值（默认 0.30）时，生成一条 `initial` 买入建议（1 份 = `U`，金额按该只基金计算）。
- 用户确认 `initial` 成交后：建立该基金的 `STRATEGY_ROUND`，`P0 = 实际成交价`，`STARTED_ON = 实际成交日`，`NEXT_DCA_ON = 成交日 + 7 天`，状态 active。
- 黄金、债券/红利不建轮次、不做金字塔/止盈/周定投（只受手动再平衡影响）。

**轮次（每只偏股基金独立）**

- 基准 `P0`：该轮第一次买入的成交价。
- 一轮从首次建仓到该轮持仓**归零**；归零后回到「等待低估」，再次满足低估才可开新轮。
- 同一轮内，已触发过的金字塔档与止盈档不重复。

**金字塔买入**

- 档位与份数：`-8% → 1 份`、`-16% → 2 份`、`-24% → 3 份`、`-32% → 2 份`、`-40% → 2 份`（每份 = 该基金的 `U`）。
- 触发条件：`price ≤ P0 × (1 − 档位)`；每档每轮只触发一次；同一天跨过的档位**全部**生成建议（份数相加）。
- 买入份额：场内 ETF → `floor(金额 / price / 100) × 100`；不足一手 → 不生成建议，余款留现金；场外基金 → 按金额申购（份额可小数）。
- 档位在**生成建议时**视为已触发并落库；用户跳过也不会在同一轮重新触发该档。

**周定投**

- 周额 = 月闲置资金 ÷ 4；再**等分给 N 只偏股基金**（每只每周 `月额 ÷ 4 ÷ N`）。
- 只有该基金轮次已开始、且其综合分位 < 高估阈值（0.70）时，才在到期日生成 `dca` 买入建议；高估期间不买、不补投。
- 到期日来自 `NEXT_DCA_ON`；生成建议后把 `NEXT_DCA_ON` 推后 7 天（按生成日 + 7）。
- 周定投**不计入** 10 份；其买入份额计入后续冻结点（若在冻结前已确认）。

**止盈（卖出）**

- 触发条件：
  - 目标止盈：`price / P0 − 1 ≥ 0.30` → 首次卖 `S0 × 50%`；之后每次比**上一次触发价**高 5% → 卖 `S0 × 10%`。
  - 估值止盈：综合分位 ≥ 0.70 → 首次卖 `S0 × 20%`；之后同样按上一次触发价 +5% → 卖 `S0 × 10%`。
- **先到先执行**：同一轮里两套谁先满足条件，谁生效（写入 `TP_RULE = target / valuation`）；另一套本轮不再生效。**同一天首次同时满足 → 目标止盈优先**。
- `S0`（原始仓位）：**首次止盈触发时冻结**。构成 = 本轮已确认的首次买入份额 + 已确认的周定投份额（**不含金字塔买入份额**，按已确认口径）；之后不随 DCA/金字塔变化。
- 卖出份额：场内 ETF → `floor(S0 × 比例 / 100) × 100`，且不超过当前持仓；场外 → `S0 × 比例`（份额保留 2 位小数），不超过当前持仓；为 0 则不生成建议。
- 止盈档位在生成建议时视为已触发；同一轮不重复。

**手动再平衡**

- 仅 active 计划可用；按「当前总资产」（现金 + 各持仓 × 最新价）的桶目标 40/10/50；桶内等权。
- 先给出预览：当前 vs 目标分布、每只基金目标份额/金额、买卖清单、预计剩余现金；用户**二次确认**后生成 `rebalance` 建议（pending）。
- 再平衡的二次确认时，**所有 active 轮次立即结束**（`P0/S0/TP_RULE/档位` 状态清零/关闭；历史保留），之后需要重新低估才能开新轮。
- 成交仍按下方「成交确认」逐笔确认；只有 active 计划可触发，暂停/结束计划不允许。
- 再平衡的买卖按场内 100 股/场外份额规则取整；若因取整/现金不足无法完成，展示原因而不是硬出单。

**失败处理**

- 价格或估值缺失/过期 → 该基金本次不产生新建议，计划页显示错误；不消费档位、不推进 DCA。
- 非交易日 → 不做任何计算（幂等空跑）。

### C. 策略引擎（纯函数）

- 新增一个无 I/O 的**策略引擎模块**：给定「计划、基金、账户、轮次、已触发档位、行情、估值、数据日期」输出「新建议 + 状态变更 + 错误」。它不访问数据库、不联网、不依赖系统时间。
- 输入/输出建议形状（决策关键部分；示意）：

  ```
  Round: { round_id, symbol, started_on, base_price, original_shares?, tp_rule?, next_dca_on?, status }
  Level: { round_id, kind: "pyramid" | "tp", level_pct, triggered_on, price, shares }
  Suggestion: { symbol, action: "buy" | "sell", kind: "initial" | "pyramid" | "tp" | "dca" | "rebalance",
                level_pct?, price, shares, amount, round_id?, note }

  evaluate(plan, funds, account, rounds, levels, trades, prices, valuations, data_date)
    -> { suggestions, state_updates, errors }
  ```

- 必须**确定性**：同输入 → 同输出；同一数据日期重复运行不得新增重复建议或重复档位。
- 评估顺序（同一基金）：校验数据 → 轮次无则看开始条件 → 有轮次则依次判断止盈 / 周定投 / 金字塔。买入与卖出可同时产生，计划页卖出优先显示。
- 状态变更由引擎给出，持久化由应用层/仓储层完成（见 D/G）。
- 计划确认（active）后由应用层调用一次引擎生成黄金/债券/红利的初始买满建议，并检查偏股基金的开始条件。

### D. 建议、成交确认与记账

- 建议落库为 `TRADE_RECORD`（pending）；每笔单独确认或跳过。
- **确认成交**时用户可修改实际份额与实际成交价（默认 = 建议值）；校验：份额/价格 > 0；买入需 `cash ≥ 实际份额 × 实际价格`；卖出不得超过当前持仓。不满足则拒绝并提示。
- 确认后在同一事务内：更新 `HOLDINGS` / `ACCOUNT` → 标记 `TRADE_RECORD` 为 confirmed 并写 `EXEC_*` → 处理轮次状态（`initial` 建轮；卖出使份额归零则关闭轮次）。
- **跳过**：标记 `skipped`；已触发的档位/DCA 到期不回退、不重发（initial 除外：估值仍低估时次日可重新出现）。
- 不记手续费/税；金额 = 份额 × 成交价。
- 计划页提供「计划成交记录」：confirmed / skipped 的建议、实际成交价/份额、日期。

### E. 计划页与向导

- 根路径 `/` 为**计划页**；`/valuation` 保留为估值页；两页互相有导航链接。
- 计划页状态：
  - 无计划（含旧计划全部结束）：显示「开始定投计划」入口。
  - 有计划：显示状态（active/paused/ended）、选基与桶、每只基金独立轮次状态（P0、S0、TP 规则、已触发档位、NEXT_DCA_ON、当前估值）、待确认建议、成交记录、手动再平衡按钮、暂停/恢复/结束按钮。
- 向导（未确认前不落库）：
  1. 开始定投计划
  2. 选基：默认桶 40/10/50、桶内等权；设置月闲置资金（÷4 = 周额）
  3. 开始条件：固定为「综合分位 ≤30%（低估）」（展示说明；不提供改阈值）
  4. 计划总资金 `T`
  5. 确认计划：列出每只基金初始买入金额、周定投周期与金额 → 确认后建 `PLAN`（active）与 `PLAN_FUND`
- 校验：每只基金按下方分类规则校验；重复代码拒绝；偏股基金必须能对应到估值配置中的指数（否则拒绝并说明）；桶权重合计 = 1。
- 每个向导步骤可回退且保留已填内容；打开向导时**不预置**任何 T、自选或默认选基。
- 计划页只做计划；不恢复旧录入页的现金/持仓/目标配置/定投表单。
- `T` 创建后不可改：界面不提供修改；如需改，先结束（或重新建计划）。

> **待确认假设**：确认计划时把 `T` 记入账户现金（`ACCOUNT.CASH_BALANCE += T`，表示本次计划投入的资金）；期初持仓沿用 `HOLDINGS`。若你要 `T` 就是全部现金或需要单独入金入口，请纠正。

### F. 计划生命周期

- 状态：`active` / `paused` / `ended`；只能通过计划页按钮转换。
- **暂停**：不再产生新建议、不推送；已生成待确认建议仍可确认/跳过；暂停期间错过的周定投不补。恢复后继续。
- **结束**：不再产生建议/推送；把未确认建议标为 skipped；持仓与现金保留；计划只读；之后允许新建计划（新 T、新选基）。
- 同一时刻只存在一个未结束计划。
- 计划页显示旧的已结束计划（只读）。

### G. 手动再平衡（实现契约）

- 预览：总资产 = `ACCOUNT.CASH_BALANCE` + Σ `HOLDINGS × 最新价`；桶目标 = 总资产 × 0.4/0.1/0.5；每桶内按只数等权。
- 对每只基金计算目标份额（场内 100 股向下取整、场外 2 位小数）、当前份额、差额 → 买卖清单；先卖后买；预计剩余现金 ≥ 0（否则提示无法完成）。
- 二次确认后：关闭全部 active 轮次；按清单生成 pending 的 `rebalance` 建议；随后按 D 节逐笔成交确认。
- 暂停/结束计划不可用；无 pending 时不生成。

### H. 持久化与数据

- 沿用 #10 建好的表：`PRICE_DAILY`、`HOLDINGS`、`ACCOUNT`、`WATCHLIST`、`PLAN`、`PLAN_FUND`、`STRATEGY_ROUND`、`STRATEGY_LEVEL`、`TRADE_RECORD`（旧表不自动 DROP，保留不用）。
- **schema 增加**：`PLAN_FUND.VENUE`（`etf` / `otc`），创建计划时写入（用于 100 股 vs 金额/份额的取整）。
- 仓储层新增：读取计划/选基/轮次/档位/待确认建议/成交记录；创建计划与选基；更新计划状态；确认/跳过建议并更新账户（事务）；关闭轮次；写入档位与建议；读取/增删 `WATCHLIST`。
- 数据：行情（ETF 现价/日线、场外净值）、估值（现有蛋卷源 + 估值配置）、基金类型（现有天天基金源）；`PRICE_DAILY` 现有方法可继续写行情。
- **场所判定**：代码属于新浪 ETF 池 → `etf`（100 股整数倍）；否则为场外（`otc`，按金额/份额小数）。
- **交易日期**：以最新交易日数据为准；数据日期落后/非交易日时不产生新建议。
- **计划与旧持仓**：账户原有持仓与计划选基不冲突即可；本规格不做旧持仓清理/迁移，总资产计算包含所有持仓。
- 日频检查入口（命令）替代旧调度：交易日收盘后运行；加载 → 引擎 → 落库建议 → 推送 → 输出摘要；同时更新 Windows 计划任务安装脚本指向该入口。

### I. 分类校验（计划选基与 valuation 自选共用）

- **偏股指数基金**：代码在基金池（场内 ETF 列表 / 场外基金列表）；类型 ∈ {`指数型-股票`, `指数型-海外股票`}；名称不含「增强」。**计划选基额外要求**能匹配到估值配置中的宽基指数（用于开始条件与估值止盈）；匹配不到则拒绝。
- **黄金 ETF**：类型 = `指数型-其他` 且名称含「黄金」。
- **债券**：类型含「债券」或「固收」（指数型债券与任意债券型都允许）。
- **红利**：名称匹配 5 个红利指数（上证红利 / 中证红利 / 央企红利 / 沪深300红利 / 红利低波），并归到对应指数。
- 计划导向的「债券或红利」桶：用户可混选，系统只校验每只是「债券」或「红利」，不设内部比例。
- valuation 自选分类：`equity` / `gold` / `dividend` / `bond`，规则同上（偏股不要求指数映射）。

### J. 每日检查与推送

- 每个交易日检查一次；有新建议（新创建的 pending 建议，含 initial/pyramid/tp/dca/rebalance）时聚合为一条推送；无新建议不推送。
- 复用现有 `notify`（PushPlus 主通道、企业微信降级）与幂等思路；推送内容含：基金、动作、原因（档位/止盈/定投/开始）、建议价格与份额/金额。
- 不发送自动再平衡（再平衡只由用户在计划页触发）。
- 数据缺失导致某基金无建议时，错误只显示在计划页（可选：下次成功推送时附带提示）；不生成错误类交易建议。

### K. 估值页扩展

- `/valuation` 增加「自选」区块：按分类添加/删除基金；添加时按 I 节校验；存储 `WATCHLIST`；**只作参考，不参与计划和规则**（计划选基独立）。
- 估值配置补充 000825（央企红利）与 000821（沪深300红利）；蛋卷无这两只数据 → 显示「暂无估值」。
- 页面导航补齐与计划页的互链。

## Testing Decisions

**好测试的标准**

- 只测外部行为：给定市场数据 + 状态 → 期望的建议、状态变化、账户变化；不测私有函数/内部结构。
- 不触网、不碰真实库（除一个可选的数据库集成测试）；用合成行情与估值；确定性输入 → 确定性输出。
- 幂等/重跑必须被测试覆盖（同一天跑两次不重复）。
- 边界与失败路径和正常路径同等重要。

**Seams（建议，请确认）**

1. **策略引擎纯函数 seam**（主 seam）：`evaluate(...)` 以状态 + 行情 + 估值为输入，输出建议和状态变更；绝大多数规则测试都打在这里。
2. **HTTP seam（Flask test client）**：计划页/向导/成交确认/再平衡/估值自选的路由，注入假仓储与假行情/估值提供者。
3. 可选的 **Oracle 集成 seam**：env-gated，只验证 schema 存在与一次「确认成交 → 账户更新」事务往返。

> 若你希望更少的 seam，可把 HTTP 层的行为也压到「应用服务函数」层测（1 个 seam）；请告诉我你更偏好哪个。

**要测的模块**

- 策略引擎：开始条件、金字塔档位与跳档、一轮只触发一次、周定投（等分、开始/暂停/恢复、不补投）、目标/估值止盈、先到先执行与同日优先级、S0 冻结、卖出取整与上限、不足一手、轮次关闭、无进度重复。
- 应用服务/路由：向导校验（分类、重复、指数映射、权重合计、T 不可改、无预置）、计划开关、逐笔成交确认与学生记账/现金不足拒绝/跳过、成交记录、手动再平衡预览/确认/清轮次、估值自选增删与分类校验、失败提示。
- 仓储（可选）：新表 schema；`VENUE`；计划/建议/成交事务。
- 估值配置：000825/000821 显示「暂无估值」。

**先例**

- 纯函数 + 路由测试：`tests/test_valuation.py`（假数据、FakeRepo、`app.test_client()`）。
- 解析测试：`tests/test_datasource.py`。
- 可选 DB 集成：`tests/test_db.py`（未设 `ASHARE_DB_PASSWORD` 时跳过）。
- 推送：`tests/test_notify.py`（假通道）。
- 测试文件均可直接 `python tests/test_*.py` 运行（不依赖 pytest）。

**必须覆盖的用例（示例）**

1. 金字塔：P0 为 100，价 92 → 1 份；价 84 → 再 2 份；价 84 同一天若此前 -8/-16 均未触发 → 3 份合计；再跑一次同日不重复。
2. 止盈：+30% → 目标止盈 50% S0；+35%（相对触发价）→ 10%；先到先执行；同日双触发 → 目标优先。
3. S0：首次止盈触发时含已确认 DCA 份额、不含金字塔份额；冻结后 DCA 不再改变基数。
4. 周定投：月 2000 → 周 500，N=2 → 各 250；高估（≥0.70）不生成且不推进/不补投；恢复后下一到期日恢复。
5. 轮次：买入确认建轮（P0=成交价）；卖出后持仓归零 → 关闭；再低估才可新轮。
6. 成交：买超现金 → 拒绝；卖超持仓 → 拒绝；跳过不回退档位。
7. 手动再平衡：预览的 40/10/50 分布与买卖清单；确认后轮次全关；取整/现金不足的提示。
8. 页面：无计划显示入口；向导不预置 T/自选；分类校验拒绝不合规代码；暂停/结束后的行为。
9. 失败：缺价/缺估值不出建议并显示错误；非交易日空跑。
10. Watchlist：四个分类的校验规则；添加/删除；不影响计划。

## Out of Scope

- 自动下单、券商接口、自动交易。
- 自动再平衡（月度/漂移）、旧报告、replay、旧台账（已删除）；旧录入页。
- 新增估值数据源补充 000825/000821；历史估值入库。
- 盘中/实时触发；分钟级数据。
- 多计划并行、多用户、登录/权限、远程访问。
- 入金/出金/期初现金与持仓的界面或迁移；旧表 DROP。
- 费用、税、分红再投、拆股等公司行为。
- 回测；策略参数可视化调参（阈值固定 30/70）。

## Further Notes

- **发布**：当前会话没有可用的 issue tracker 与 triage 标签；本规格保存在仓库文档中。若要把本规格发布为 issue 并打 `ready-for-agent` 标签，请运行 `/setup-matt-pocock-skills`（配置好 tracker 后我可以发布）。
- **Seams 待确认**：见「Testing Decisions」——我建议保留 2 个主要 seam（引擎纯函数 + HTTP），1 个可选 DB 集成。
- **按对话推断、需你确认的实现假设**（未在对话中直接问过）：
  1. 计划总资金 `T` 在确认计划时计入账户现金（`+= T`）；期初持仓沿用 `HOLDINGS`，不重置。若你要 `T` 就是账户全部现金或需要入金入口，请纠正。
  2. 周定投到期日以「轮次开始日 + 7 天」起算、生成后按数据日 + 7 推进；暂停期间错过的周定投不补。
  3. `S0` 只含首次买入份额 + 周定投份额，不含金字塔份额（严格按已确认口径）。
  4. 再平衡的「二次确认」时立刻关闭所有 active 轮次；之后再逐笔确认成交。
  5. 「可重开」= 结束后可**新建**计划（旧计划只读），而不是恢复同一计划。
  6. 桶权重允许在向导中调整（默认 40/10/50）；开始条件阈值固定 30%、高估固定 70%。
  7. 同一基金同一天可以同时有止盈卖出与周定投买入建议（不互相抑制）；计划页卖出在前。
  8. 场内/场外的判定：代码在新浪 ETF 池 → 场内（100 股取整），否则场外（按金额/份额小数）。
- **已拆票（本地 tracker，11–19）**：#11 计划页与定投计划向导；#12 初始买满与成交确认记账；#13 偏股轮次：低估开始与金字塔；#14 计划生命周期：暂停 / 结束 / 重开；#15 周定投；#16 止盈（目标 + 估值）；#17 手动再平衡；#18 每日检查与条件推送；#19 估值自选（仅参考）。
- 已有旧表（ETF / TARGET_ALLOC / DCA_PLAN / REBALANCE_LOG / RUN / PUSH_LOG / RUN_SNAPSHOT / EXECUTION_LOG）仍在库中、未使用，未自动删除。
