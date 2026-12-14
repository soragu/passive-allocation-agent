# 02: Oracle 持久化（配置与行情入库）

**What to build:** 把 01 的输入从本地配置文件迁到 Oracle（`127.0.0.1:1521/FREEPDB1`，独立 `ASHARE` schema）：建表脚本、读写封装、`MERGE` 幂等；行情写入 `PRICE_DAILY`；同一 run 重跑得到与 01 相同的报告。

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] 建表脚本幂等可重跑，覆盖 `ETF`/`PRICE_DAILY`/`TARGET_ALLOC`/`DCA_PLAN`/`HOLDINGS`/`ACCOUNT`/`REBALANCE_LOG`/`RUN`
- [ ] 目标配置、持仓、现金可从库读写；权重合计 ≠ 100% 被拒绝
- [ ] 重复写入同一 `(SYMBOL, TRADE_DATE)` 不产生重复行（`MERGE`）
- [ ] 同一输入重跑，报告与 01 一致
