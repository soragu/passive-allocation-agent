# 被动配置助手 · passive-allocation-agent

个人用的被动指数配置工具。**2026-12-18 起按用户策略重构**（除估值页外旧功能全删重做）：

- **计划页**（#11–#18 已实现）：定投计划向导（选基 → 周定投基数 → 开始条件 → 计划总资金 → 确认）、开始/暂停/结束、金字塔定投、目标止盈 / 估值止盈（先到先执行）、周定投、每笔成交确认后自动记账、手动再平衡（按总资产 40/10/50，二次确认）、每日检查与推送。
- **宽基估值页**（#19 起）：23 个宽基指数 + 黄金分组（上海金 / Au99.99，暂无估值；14 只场内黄金 ETF + 场外联接）+ 对应 ETF / 场外被动指数基金（央企红利 / 沪深300红利显示「暂无估值」）；支持「自选」`WATCHLIST`（按分类校验，仅参考、不影响计划）。

> 当前状态：旧录入页、目标配置、漂移再平衡、定投计划、报告、replay、台账已清理；**#11–#19 已全部实现**（计划页 + 策略规则 + 每日检查推送 + 估值自选）。当前系统规格见 [`docs/spec.md`](docs/spec.md)，策略规则与全部确认项见 [`docs/strategy-rules.md`](docs/strategy-rules.md)。仅供本人参考，不构成投资建议。

## 当前可用

| 能力 | 说明 |
|---|---|
| 计划页（#11） | `GET /`：开始定投计划 + 五步向导（选基分类校验、桶权重默认 40/10/50、月闲置资金 → 周额、开始条件 30%、计划总资金 T、确认页列出每只基金初始买入与周定投金额）；确认后创建 active 计划；T 创建后不可改 |
| 成交确认（#12） | 计划页列出待确认建议（黄金 / 债券 / 红利初始买满）；每笔可改实际成交价与实际份额后确认或跳过；确认后自动更新现金 / 持仓并写入计划成交记录；现金不足 / 超卖拒绝 |
| 日检与偏股轮次（#13） | 计划页「运行检查（手动）」按最新交易日数据：每只偏股基金低估时生成首次 1 份建议，确认后建轮 `P0` = 成交价；-8/-16/-24/-32/-40% → 1/2/3/2/2 份，跨档全买、每档一轮一次、不足一手不出建议；缺价/缺估值/陈旧数据报错不出建议；非交易日空跑 |
| 计划生命周期（#14） | 计划页「暂停 / 恢复 / 结束 / 开始新计划」：暂停时不产生新建议、待确认建议仍可确认；结束自动跳过未确认建议、持仓保留、旧计划只读；同一时间只允许一个未结束计划 |
| 周定投（#15） | 每只偏股基金自轮次开始日 + 7 天起，按周额（月闲置 ÷ 4 ÷ 偏股只数）在到期日且综合分位 <70% 时生成 `dca` 建议；高估暂停、回落后恢复；生成后到期日推进 7 天；计划页显示周金额与下次定投日 |
| 止盈（#16） | 目标止盈（+30% 卖 S0 的 50%）与估值止盈（综合分位 ≥70% 卖 S0 的 20%）先到先执行、同日目标优先；S0 首次止盈触发时冻结（含已确认周定投、不含金字塔）；之后上次触发价每 +5% 卖 S0 的 10%；场内 100 股 / 场外份额、不超过持仓；轮次持仓清零即结束 |
| 手动再平衡（#17） | 计划页「手动再平衡」：按计划内资产（现金 + 计划基金持仓）的 40/10/50（桶内等权）预览平衡后的资金分布与买卖清单；二次确认后生成待确认建议并结束全部进行中的轮次；仅进行中计划可用 |
| 每日检查与推送（#18） | `python src\plan_run.py`（交易日收盘后；`--no-push` 只落库）：按当日行情/估值运行全部规则、落库新建议；有新建议时聚合推送（PushPlus 主通道、企业微信降级），无新建议不推；非交易日空跑；不触发再平衡；`scripts\install_schedule.ps1` 已指向该入口 |
| 估值自选（#19） | 宽基估值页「自选」：按分类（偏股指数基金 / 黄金 ETF / 红利 / 债券）添加、删除；添加时校验分类与代码存在；`WATCHLIST` 持久化；仅参考，不参与计划选基与规则；配置新增央企红利 / 沪深300红利（暂无估值） |
| 黄金分组 | 宽基估值页新增「黄金」组：指数行「黄金（上海金 / Au99.99）」显示「暂无估值」（蛋卷无黄金估值）；列出 14 只场内黄金 ETF + 47 只场外联接 / 黄金基金；排除黄金股 / 黄金产业 / 货币 ETF；仅行情与标的参照，不参与计划规则 |
| 宽基估值页 | `GET /valuation`：23 个宽基指数 + 黄金分组；PE/PB 综合分位 → 低估/适中/高估；场内 ETF / 场外被动指数基金；搜索、排序、基础筛选（只读，不参与计划） |
| 数据源 | 蛋卷 `index_eva`（估值）、新浪 `etf_hq_fund`（ETF 列表/现价）、天天基金 `Fund_JJJZ_Data.aspx` / `fundcode_search.js`（场外净值、类型）、东财 `push2his`（日线） |
| 推送 | PushPlus 主通道 + 企业微信机器人降级（`notify.py`；每日检查有新建议时才推送，见 #18） |
| 存储 | Oracle `ASHARE` schema；新表见下 |

## 目录结构

```
src/
  datasource/     行情与基金数据源（缓存、重试、绕系统代理）
  db.py           Oracle 访问层（建表、行情、计划 / 成交 / 轮次 / 自选）
  fundpool.py     基金分类 / 计划选基与自选校验（纯函数）
  strategy.py     日检规则引擎（低估开始 / 金字塔 / 周定投 / 止盈，纯函数）
  trades.py       份额取整 / 成交确认校验 / 初始买满建议（纯函数）
  daily.py        每日检查执行与条件推送
  plan_run.py     每日检查 CLI（Windows 计划任务调用；`--no-push` 只落库）
  notify.py       双通道推送
  valuation.py    宽基估值：综合分位判定 / 基金分类 / 名称匹配（纯函数）
  webapp/         本机 Web（Flask，仅 127.0.0.1）：计划页 + 宽基估值页
scripts/          Windows 计划任务安装脚本（install_schedule.ps1）
config/settings.yaml   目前只保留 valuation 配置（计划/选基在计划页里录入，存 Oracle）
sql/                   建用户 + 建表脚本
tests/                 纯函数与路由测试（标准库直接跑，不依赖 pytest）
docs/                  设计文档 + 规格 + 策略提案
```

## 环境要求

- Windows + Python 3.11+
- Oracle Free（Docker）：`127.0.0.1:1521/FREEPDB1`，独立 schema `ASHARE`
- 依赖见 `requirements.txt`：pandas / pyarrow / requests / PyYAML / python-dotenv / oracledb / Flask

## 快速开始

1. **装依赖**：`pip install -r requirements.txt`
2. **建库**（首次）：按 `sql/00_create_user.sql` 建 `ASHARE` 用户，再建表：`python src\db.py --ensure-schema`
3. **配置 `.env`**（复制 `.env.example`）：`ASHARE_DB_USER` / `ASHARE_DB_PASSWORD` / `ASHARE_DB_DSN`；推送可选 `PUSHPLUS_TOKEN` / `WECOM_WEBHOOK`
4. **启动页面**：

   ```powershell
   python src\webapp\app.py --port 5173
   ```

   打开 `http://127.0.0.1:5173/`（计划页）或 `/valuation`（宽基估值）。

5. **每日检查**（交易日收盘后；可手动，也可交给 Windows 计划任务）：

   ```powershell
   python src\plan_run.py --no-push     # 只落库新建议
   python src\plan_run.py               # 落库并按需推送
   .\scripts\install_schedule.ps1       # 注册 Windows 计划任务（工作日 22:00，等蛋卷估值更新后再跑）
   ```

## 数据表（Oracle · ASHARE）

- 保留：`PRICE_DAILY`、`HOLDINGS`、`ACCOUNT`
- 新增：`WATCHLIST`、`PLAN`、`PLAN_FUND`、`STRATEGY_ROUND`、`STRATEGY_LEVEL`、`TRADE_RECORD`
- 旧表（`ETF` / `TARGET_ALLOC` / `DCA_PLAN` / `REBALANCE_LOG` / `RUN` / `PUSH_LOG` / `RUN_SNAPSHOT` / `EXECUTION_LOG`）不再由建表脚本创建，已有库中保留未删。

建表脚本幂等：重复执行时忽略 `ORA-00955`（对象已存在）与补列 `ALTER` 的 `ORA-01430`（列已存在）。

## 测试

每个测试文件都能直接跑（不依赖 pytest）：

```powershell
Get-ChildItem tests\test_*.py | ForEach-Object { python $_ }
```

已有数据源 / 推送 / db schema / 宽基估值与自选 / 计划页与选基校验 / 成交确认与记账 / 日检与偏股轮次 / 计划生命周期 / 周定投 / 止盈 / 手动再平衡 / 每日检查与推送测试；全量 98 项。

## 文档

- [docs/spec.md](docs/spec.md) — 当前系统规格（已与 #11–#19 实现同步：计划 / 策略 / 估值 / 自选 / 日检推送）
- [docs/strategy-rules.md](docs/strategy-rules.md) — 策略规则引擎提案与全部确认项
- [docs/plan-strategy-spec.md](docs/plan-strategy-spec.md) — 定投计划与策略引擎实施规格
- [docs/index-valuation-page.md](docs/index-valuation-page.md) — 宽基估值与标的列表页设计
- [docs/design.md](docs/design.md) — 历史设计文档（旧版目标配置 / 漂移再平衡）
- [GLOSSARY.md](GLOSSARY.md) — 领域词与架构词
- [AGENTS.md](AGENTS.md) — 协作规则、环境预检、踩坑复盘

## 数据来源

- 历史日线：东财 `push2his`（前复权，2015 起）
- ETF 列表 / 可选池：新浪 `etf_hq_fund`
- 场外基金净值 / 类型：天天基金
- 估值：蛋卷 `index_eva`
- 需要 `requests.Session().trust_env = False` 绕开系统代理（本机代理连不上行情源）

## 免责声明

本项目为个人工具，基于公开数据生成提示，仅供本人参考，不构成任何投资建议。据此操作，风险自担。
