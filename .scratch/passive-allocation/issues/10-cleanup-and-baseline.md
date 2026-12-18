# #10 清理与基线（2026-12-18）

## 目标

按用户确认的「**除估值页外，旧功能全删重做**」清理旧功能、建立新 schema 基础，
为 #11 策略引擎 / #12 计划页 / #13 调度推送 / #14 估值自选 做准备。

## 范围

**删除（旧功能）**

- 录入页（现金/持仓/目标配置/定投表单）及校验
- 目标配置 / 漂移再平衡 / 定投计划 / 报告 / replay / 旧调度 / 台账
- 对应模块与测试：`src/portfolio/*`、`src/report/*`、`src/gate.py`、`src/ledger.py`、
  `src/replay.py`、`src/schedule.py`、`src/run.py`、`src/webapp/validation.py`、
  `src/webapp/templates/form.html`、相关旧测试

**保留**

- 宽基估值页 `/valuation` 与 `valuation.py` / `datasource/*`
- `notify.py`（推送）
- Oracle 连接与建表机制
- `PRICE_DAILY`、`HOLDINGS`、`ACCOUNT`

**新增 schema**

- `WATCHLIST`、`PLAN`、`PLAN_FUND`、`STRATEGY_ROUND`、`STRATEGY_LEVEL`、`TRADE_RECORD`
- 旧表（ETF / TARGET_ALLOC / DCA_PLAN / REBALANCE_LOG / RUN / PUSH_LOG / RUN_SNAPSHOT / EXECUTION_LOG）
  不再由建表脚本创建；已有库中保留未自动删除

## 验收

- [x] 旧模块与测试已删除，`src/tests` 无残留引用
- [x] 剩余测试通过（test_datasource 8、test_db 2、test_notify 10、test_valuation 13）
- [x] 新 schema 已对真实 Oracle 建表（`python src\db.py --ensure-schema`）
- [x] `GET /valuation` 200；`GET /` 302 → `/valuation`；`GET /save` 404
- [x] `config/settings.yaml` 只保留 `valuation` 段
- [x] README / AGENTS 更新；本地票更新
- [ ] 旧表 DROP：保留在库中，待用户确认后另行清理

## 备注

- `STRATEGY_LEVEL.LEVEL` 为 Oracle 保留字，列名改为 `LEVEL_PCT`（见 AGENTS §六）。
- 计划页（#12）建成前，`/` 暂时重定向到 `/valuation`。
