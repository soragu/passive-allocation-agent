# 被动配置助手 · passive-allocation-agent

个人用的被动指数配置工具：维护目标配置（核心/卫星 × 股票/债券/现金），按定投计划提醒买入，监测实际权重相对目标的漂移，超阈值或到期时生成再平衡交易清单，并把报告推到微信。

> 仅供本人参考，不构成投资建议。不选股、不预测、不代客。

## 它做什么

| 能力 | 说明 |
|---|---|
| 定投 | 固定金额、固定周期；份额 `floor(金额 / 价格 / 100) × 100` |
| 漂移 | `实际权重 − 目标权重`；`abs(漂移) > 阈值`（默认 5%）触发 |
| 再平衡 | 先卖后买、按 100 份取整、受 `min_trade` 过滤、现金流必须 `≥ 0` |
| 核心/卫星 | 核心 ≥ 70%、卫星 ≤ 30%，越界提示并阻止出单 |
| 质量闸门 | 价格缺失/过期、权重合计 ≠ 100%、数据库不可用 → fail-closed，只告警不出清单 |
| 推送 | PushPlus 主通道 + 企业微信机器人降级；`push_id = run_id:content_hash` 幂等 |
| 调度 | 非交易日静默；本月无 run → 月度检查（含补跑）；1/7 月强制再平衡；定投到期日运行 |
| 台账 | 建议 vs 实际执行、执行率、未执行清单、滑点，可导出 CSV |
| 录入页 | Flask 单页，仅监听 `127.0.0.1` |
| 宽基估值 | 只读页面：21 个宽基指数的 PE/PB 分位（综合分位 → 低估/适中/高估），以及对应的场内 ETF / 场外被动指数基金；支持搜索、排序与基础筛选（不参与决策） |

规则全部确定性、可复现：同输入 → 同输出；`replay <run_id>` 用当期快照重放，报告逐字节一致。

## 目录结构

```
src/
  portfolio/      纯函数决策：plan() / dca_shares() / models
  datasource/     行情：东财 push2his 日线、新浪 etf_hq_fund 列表（重试 + 缓存 + 绕系统代理）
  report/         把 Plan 渲染成 Markdown（确定性）
  gate.py         数据质量闸门（纯函数）
  notify.py       双通道推送 + 重试 + 幂等
  run.py          主流程：配置 → 取价 → 闸门 → plan() → 渲染 → 落盘 → 写库 → 推送
  schedule.py     调度决策（周末/节假日静默、月度检查/补跑、定投到期、半年兜底）
  replay.py       按 RUN_SNAPSHOT 重放
  ledger.py       执行落差台账：pending / record / monthly / export
  webapp/         本机录入页 + 宽基估值页（Flask + 校验 + 模板）
  valuation.py    宽基估值：综合分位判定 / 基金分类 / 名称匹配（纯函数）
  db.py           Oracle 访问层（MERGE 幂等、快照、推送日志、台账）
config/settings.yaml   运行配置（目标/持仓/现金/定投/policy）
sql/                   建用户 + 建表脚本
scripts/               安装 Windows 计划任务
tests/                 纯函数与路由测试（标准库直接跑，不依赖 pytest）
docs/                  设计文档 + spec
research/              选股/LLM 实验与 12 年被动回测记录
```

## 环境要求

- Windows + Python 3.11+
- Oracle Free（Docker）：`127.0.0.1:1521/FREEPDB1`，独立 schema `ASHARE`
- 依赖见 `requirements.txt`：pandas / pyarrow / requests / PyYAML / python-dotenv / oracledb / Flask

## 快速开始

1. **装依赖**

   ```powershell
   pip install -r requirements.txt
   ```

2. **建库**（首次）：先按 `sql/00_create_user.sql` 建 `ASHARE` 用户，再建表

   ```powershell
   python src\db.py --ensure-schema
   ```

3. **配置 `.env`**（复制 `.env.example`）

   ```
   ASHARE_DB_USER=ashare
   ASHARE_DB_PASSWORD=...
   ASHARE_DB_DSN=127.0.0.1:1521/FREEPDB1
   PUSHPLUS_TOKEN=...          # 可选，推送
   WECOM_WEBHOOK=...           # 可选，降级通道
   ```

4. **配置 `config/settings.yaml`**：现金、目标配置、持仓、policy、定投计划

5. **生成报告**

   ```powershell
   python src\run.py --config config\settings.yaml --source db --out runs\report.md
   ```

   加 `--push` 推送；加 `--force-rebalance` 无视阈值强制再平衡；
   YAML 模式想写入库时加 `--write-db`。

## 常用命令

| 用途 | 命令 |
|---|---|
| 生成报告（读库） | `python src\run.py --config config\settings.yaml --source db` |
| 生成并推送 | `python src\run.py --source db --push` |
| 把 YAML 写入库 | `python src\run.py --write-db` |
| 强制再平衡 | `python src\run.py --source db --force-rebalance` |
| 重放某一期 | `python src\replay.py 2026-12-16-rebalance [--check]` |
| 本机录入页 | `python src\webapp\app.py --port 5173` |
| 宽基估值页 | 与录入页同端口：`http://127.0.0.1:5173/valuation` |
| 调度器（手动跑一次） | `python src\schedule.py` |
| 安装计划任务 | `.\scripts\install_schedule.ps1` |
| 定投计划增删改查 | `python src\db.py --dca-list` / `--dca-add 510300 --amount 2000 --next 2027-01-15` / `--dca-remove 510300` / `--dca-next 510300 2027-02-15` |
| 未执行建议 | `python src\ledger.py pending --month 2026-12` |
| 记录成交 | `python src\ledger.py record --run-id 2026-12-16-rebalance --symbol 510300 --action buy --price 4.10` |
| 月度执行落差报告 | `python src\ledger.py monthly --month 2026-12` |
| 导出台账 CSV | `python src\ledger.py export --out runs\execution_log.csv --month 2026-12` |

## 配置说明（`config/settings.yaml`）

```yaml
cash: 10000
target:
  - {symbol: "510300", name: "沪深300ETF", asset_class: equity, tier: core, weight: 0.40}
  - {symbol: "cash",   name: "现金",       asset_class: cash,   tier: core, weight: 0.10}
holdings:
  "510300": 3000
dca:
  - {symbol: "510300", amount: 2000, period: monthly, lot: 100, next_date: "2026-12-20"}
policy:
  threshold: 0.05      # 漂移阈值（占总资产）
  min_trade: 1000      # 最小交易额（元）
  lot: 100             # 一手份额
  core_min: 0.70
  sat_max: 0.30
```

- 目标权重合计必须 = 1.0，现金用保留符号 `cash` 表示（平衡项，不会被单独卖出）。
- `asset_class` ∈ `equity / bond / cash`；`tier` ∈ `core / satellite`。
- 定投 `next_date` 到期后报告会出现「本期定投」清单，成功后自动推进一个周期。

## 数据表（Oracle · ASHARE）

`ETF`、`PRICE_DAILY`、`TARGET_ALLOC`、`DCA_PLAN`、`HOLDINGS`、`ACCOUNT`、`REBALANCE_LOG`、`RUN`、`RUN_SNAPSHOT`、`PUSH_LOG`、`EXECUTION_LOG`。

建表脚本幂等：重复执行时忽略 `ORA-00955`（对象已存在）。

## 测试

每个测试文件都能直接跑（不依赖 pytest）：

```powershell
Get-ChildItem tests\test_*.py | ForEach-Object { python $_ }
```

共 100 个用例，覆盖纯决策、解析、渲染、闸门、推送、调度、重放、台账、录入页校验与宽基估值。

## 文档

- [docs/design.md](docs/design.md) — 设计文档（v0.8 被动配置）
- [docs/spec.md](docs/spec.md) — 规格与验收
- [GLOSSARY.md](GLOSSARY.md) — 领域词与架构词
- [AGENTS.md](AGENTS.md) — 协作规则、环境预检、踩坑复盘

## 数据来源

- 历史日线：东财 `push2his`（前复权，2015 起）
- ETF 列表 / 可选池：新浪 `etf_hq_fund`
- 交易日历：沪深 300 指数最新交易日
- 需要 `requests.Session().trust_env = False` 绕开系统代理（本机代理连不上行情源）

## 免责声明

本项目为个人工具，基于公开数据自动生成报告，仅供本人参考，不构成任何投资建议。据此操作，风险自担。
