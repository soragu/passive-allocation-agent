# Spec: 被动配置助手（指数 ETF + 定投 + 再平衡）

## Problem Statement

使用者有一笔可投资金（5–20 万），想按指数化思路建仓——买宽基 ETF、配置股/债比例、定投、定期再平衡——但执行层面做不下去：定投会因涨跌中断，再平衡会因情绪推迟，持仓比例慢慢偏离目标，最后变成「既不分散、也没纪律」的账户。

此前尝试的「选股 + 个股体检」方向已被实测否决：2025-12 ~ 2026-12 的个股技术分 IC = −0.021（t = −0.76），跑不赢随机选股（78% 随机组合更优）；追加的 LLM+消息面实验也未达显著（fwd5 IC = +0.221，t = 1.11）。这说明**主动选股没有可测量优势**。

因此系统改为**被动配置**：不做选择，只做「按目标配置买入、监控漂移、按规则再平衡」这套确定性纪律。

## Solution

一个仅供个人使用的本地工具：维护一份目标配置（核心/卫星 × 股票/债券/现金），按定投计划定期提醒买入，监测实际权重相对目标的漂移，偏离超阈值或到期时生成再平衡交易清单（卖超配、买低配），并通过微信推送提醒执行。

它不选股、不预测、不择时。它把「低买高卖」从主观判断变成一条可执行的规则：**比例偏了就调回来**。

## User Stories

1. As a 投资者, I want 系统按我设定的目标配置（股/债/现金）计算每类资产的当前权重，so that 我清楚自己的实际配置偏离了多少。
2. As a 投资者, I want 在定投日收到「买什么、买多少、可买几份」的提醒，so that 我不会因为行情波动而中断定投。
3. As a 投资者, I want 定投金额与周期固定、不随涨跌调整，so that 我能真正执行「不管涨跌都买」。
4. As a 投资者, I want 系统计算定投的平均成本并与市场均价对比，so that 我看到「低位多买」到底省了多少。
5. As a 投资者, I want 系统监测每类资产的权重漂移（实际 − 目标），so that 我知道什么时候该再平衡。
6. As a 投资者, I want 漂移超过阈值（默认 5%）时收到提醒，so that 我不会让配置长期跑偏。
7. As a 投资者, I want 再平衡时给出「卖哪只、卖多少、买哪只、买多少」的具体清单，so that 我能直接照着下单。
8. As a 投资者, I want 再平衡只交易超过最小金额的部分，so that 我不会为 200 块的偏离付手续费。
9. As a 投资者, I want 所有交易按 100 份取整并给出实际金额，so that 清单可直接执行、不会出现买不进的零头。
10. As a 投资者, I want 系统校验核心/卫星比例（核心 ≥ 70%、卫星 ≤ 30%），so that 我的卫星仓不会失控。
11. As a 投资者, I want 把宽基、红利、债券、跨境 ETF 都纳入可选池，so that 我能按配置需要自由组合。
12. As a 投资者, I want 在本机网页录入/修改 ETF 持仓份额与可用现金，so that 系统基于真实仓位计算。
13. As a 投资者, I want 录入时被校验（份额为 100 整数倍、权重合计 100%、代码在可选池内），so that 我的输入错误立刻被拦下。
14. As a 投资者, I want 净值自动由「现金 + 各 ETF 市值」算出，so that 我只维护现金一个数。
15. As a 投资者, I want 月度收到配置报告（实际 vs 目标、漂移、净值、下期计划），so that 我能定期复盘。
16. As a 投资者, I want 每期报告与净值快照被归档且可回溯，so that 我能看到配置演变。
17. As a 投资者, I want 任何一期都能用当时的输入重放且结果一致，so that 结论可复核。
18. As a 投资者, I want 重复执行不会产生重复推送，so that 补跑不会刷屏。
19. As a 投资者, I want 数据缺失/过期/数据库不可用时系统不出清单、只告警，so that 我永远不会按半截数据调仓。
20. As a 投资者, I want 系统记录「建议的再平衡 vs 我实际做的」，so that 月底能看到自己的执行率。
21. As a 投资者, I want 推送走 PushPlus 且失败自动切企业微信机器人，so that 单一通道故障不让我漏掉提醒。
22. As a 投资者, I want 目标配置、定投计划、再平衡阈值都可配置，so that 系统适配我的风险偏好。
23. As a 投资者, I want 红利只通过红利 ETF 参与、不选个股，so that 「收息」不变成「选股」。
24. As a 投资者, I want 系统在核心权重低于下限或卫星超上限时明确提示，so that 我知道该往哪边补。

## Implementation Decisions

**范围**：只做被动配置。选股、择时、个股分析、换仓建议一律不做（v0.6/E10 已证无预测能力）。

**模块划分**：

- `datasource`：ETF 列表/净值（新浪 `etf_hq_fund`）、ETF 历史日线（东财 `push2his`，前复权含分红再投资）、腾讯 `fqkline` 备用；带重试、限速、缓存与降级。东财 `push2`（实时列表）因连续请求封 IP 已弃用。
- `portfolio`：**纯函数包，对外只有 `plan()` 与 `dca_shares()`，已完成并通过 12 个测试**——
  - `models`：`Instrument` / `TargetWeight` / `Portfolio(cash, holdings)` / `Policy` / `Violation` / `Position` / `Order` / `Plan` / `DcaPlan`，以及保留符号 `CASH`；
  - `plan(portfolio, target, prices, instruments, policy) → Plan`：唯一决策入口。内部完成目标校验（权重和=100%、未知标的、缺价、核心/卫星区间）、账户对账（未跟踪持仓一律拒绝，不静默稀释）、估值、漂移、**先卖后买**的订单，以及现金流可行性（`cash_after ≥ 0`）。
  - `Plan` 返回中间态与诊断：`positions[]`（权重/漂移）、`breaches[]`、`orders[]`、`cash_before`、`cash_after`、`violations[]`（结构化 `Violation(kind, symbol, actual, limit)`）、`feasible`。
  - `dca`：`dca_shares`（固定金额→份额，按 lot 取整）。`dca_series`（测试夹具）已删除；核心/卫星校验已并入 `plan()` 的 violations；旧导出 `weights`/`drift`/`over_threshold`/`rebalance` 已删除。
- `report`：把配置表、漂移、交易清单渲染成 Markdown（全文即推送正文）。
- `notify`：PushPlus 主 + 企微机器人降级，重试与幂等；只记 `accepted`/`failed`，不做送达回执。
- `webapp`：本机 ETF 持仓/现金/目标配置/定投计划录入页（Flask，仅 `127.0.0.1`）。
- `ledger`：执行落差台账（建议再平衡 vs 实际执行）。
- `scheduler`：定投日提醒、周期性漂移检查、半年兜底再平衡、月度报告、幂等、`replay`。
- `db`：Oracle 连接池 + `MERGE` 封装。

**存储（Oracle Free / FREEPDB1）**：复用 `127.0.0.1:1521/FREEPDB1`，独立 `ASHARE` schema。表：`ETF`（代码/名称/资产类别/核心或卫星）、`PRICE_DAILY`（前复权收盘）、`TARGET_ALLOC`（scope/symbol/weight）、`DCA_PLAN`（symbol/amount/frequency/lot）、`HOLDINGS`（symbol/shares）、`ACCOUNT`（单行现金）、`REBALANCE_LOG`（run_id/action/value/shares）、`RUN`（幂等 + 快照哈希 + 参数版本）。

**Oracle 适配**：无 `INSERT OR REPLACE`，一律 `MERGE`；标识符不加双引号、统一大写；`RANK` 等保留字改名；自增用 `GENERATED ALWAYS AS IDENTITY`；日粒度 `DATE`、抓取时刻 `TIMESTAMP(6) WITH TIME ZONE`；JSON 存 `CLOB` + `IS JSON`。

**决策规则（全部确定性、无预测）**：

- 定投：`份额 = floor(金额 / 净值 / 100) × 100`，固定金额与周期，不择时；
- 漂移：`实际权重 − 目标权重`，`abs(漂移) > 阈值（默认 5%）` 触发；
- 再平衡：超配卖出 gap、低配买入 gap，`|gap|` 按金额判断（`> 阈值 × 总资产`），并受 `min_trade`（默认 1000 元）过滤；份额按 100 取整；
- 核心-卫星：核心权重 ≥ `core_min`（默认 70%）、卫星 ≤ `sat_max`（默认 30%），越界即提示；
- 红利：只投红利 ETF（如 510880），不选个股。

**已用回测验证的默认值（12 年数据，2015–2026）**：

- 股 60 / 债 30 / 现金 10；核心 80 / 卫星 20；
- 再平衡阈值 5% + 半年兜底；
- 定投每月固定金额。

**幂等与可复现**：`run_id = f"{trade_date}-{type}"`；推送幂等键 `push_id = run_id + content_hash`；每期记录 `data_snapshot_hash / strategy_version`，`replay <run_id>` 必须逐字节复现。

**fail-closed**：启动先 `SELECT 1 FROM DUAL`；价格缺失/过期、权重合计 ≠ 100% 时中止，只发告警，不出清单。

## Testing Decisions

**唯一主接缝 = 纯决策边界**：`src/portfolio` 的三个纯函数模块接受普通数据结构（持仓 + 目标权重 + 价格 + 定投计划），返回漂移、交易清单、定投份额、核心卫星校验结果。所有规则在此接缝上穷举测试，不碰 HTTP 与数据库。

**已有测试**：`tests/test_portfolio.py`，**11 个用例全部通过**，覆盖：权重和恒为 1、漂移符号、阈值内不动、超配卖/低配买、`min_trade` 过滤、100 份取整、定投份额取整、**低位多买（平均成本 3.445 < 均价 3.589）**、核心卫星通过/越界。用 stdlib 直接跑（`python tests/test_portfolio.py`），不依赖 pytest。

**次级接缝**：`datasource` 藏在 Protocol 后，单测用固定响应替换真实网络；数据库只做一条 `MERGE upsert 幂等` 契约测试，环境变量门控、默认不跑。

**什么样的测试是好的**：只断言外部行为（给定持仓与目标，输出的交易/份额/漂移），不断言内部中间态或实现细节。

**prior art**：`research/backtest_passive.py` 已用同样的纯函数口径回测定投/再平衡；测试沿用 `research/experiments.py` 的纯函数风格。

## Out of Scope

- 选股、个股分析、择时、加仓/减仓判断（v0.6/E10 已否决）
- 自动下单、券商接口对接
- 多用户、账号体系、远程/手机访问（录入页仅本机）
- 盘中实时监控（仅盘后 EOD）
- 推送「送达回执」（家宽本机无固定公网 IP/回调，只能受理级确认）
- 幸存者偏差校正、完整撮合回测（被动规则不需要）
- 个股财报/基本面分析

## Further Notes

- **12 年回测结论（§12）**：资产配置把回撤从 −49%（纯沪深300）压到 −9%（60/40）；再平衡相对不调有约 4.7pp 累计超额；定投赢不了一次性（+20.7% vs +44.0%，市场长期向上时），但降低了择时风险；红利长期年化最高（7.8%）但回撤不更小（−67%），**不能当抗跌资产**；标普500 夏普最高（+13.4%/−30%）。
- Oracle `ASHARE` 用户已创建且可连接（`127.0.0.1:1521/FREEPDB1`），口令进 `.env`。
- ETF 数据已实测：新浪 `etf_hq_fund` 可取列表；东财 `push2his` 可取 2015 起历史（510300/510500/510880/511010/513500/159915 均可用）；腾讯 `fqkline` 仅 640 根作备用。
- 数据截止 2026-12-11；实验与回测代码在 `research/`，结果在 `research/out/`。

## 已评审提案（v0.9，2026-12-18）：宽基估值与标的列表页

> 详细设计见 [`index-valuation-page.md`](index-valuation-page.md)；评审已通过，待排期开 issue。

**用户故事（已评审）**

25. As a 投资者, I want 在本机看到宽基指数的 PE/PB 与历史分位（低估/适中/高估），so that 我判断当前配置位置时有个客观参照。
26. As a 投资者, I want 看到每个宽基指数对应的 ETF 与场外指数基金的代码、名称、价格/净值，so that 我能找到可执行的具体标的。
27. As a 投资者, I want 估值源不可用时页面有明确提示，so that 我不会把旧数据当新数据。
28. As a 投资者, I want 能搜索、排序并用基础筛选（分组、估值档、场内外、基金分类、份额类别、联接、最小规模、我的配置）过滤标的，so that 我在几百只标的里快速定位。
29. As a 投资者, I want 看到基金是股票型/海外股票型/债券型/其他，so that 我知道这是哪类资产（指数基金没有混合型）。

**Implementation Decisions（已评审）**

- 只读页面 `GET /valuation`（入口「宽基估值」）；**不改** `plan()`、报告、推送、调度、台账；**不写 Oracle**（不存历史估值）；
- 范围：**A 股主要宽基 + 跨境 + 红利**（21 个指数）；
- 判定：**综合分位 = PE 分位与 PB 分位的平均**（仅一侧有效用一侧）；≤ 30% 低估、≥ 70% 高估；|PE 分位 − PB 分位| ≥ 30% 标「PE/PB 分化」；不使用源 `eva_type`；
- 场外：**全部被动指数基金**（剔除「增强」），**A/C 不合并**；
- 数据源：蛋卷 `index_eva`（估值）、新浪 `etf_hq_fund`（ETF/现价）、天天基金 `Fund_JJJZ_Data.aspx`（场外净值）、`fundcode_search.js`（基金类型）；
- 缓存 6h；各源独立降级，估值源失败只出提示不影响标的列表。

**Out of Scope（本提案）**：把估值接入交易规则/报告/推送；行业主题与个股估值；需付费或需 Key 的估值源；历史估值入库。
