# 06: 调度与 replay

**What to build:** 用 Windows 计划任务按节律运行：定投日提醒、周期漂移检查、半年兜底再平衡；`run_id` 幂等；`replay <run_id>` 用当期快照重放，报告逐字节一致。

**Blocked by:** 05

**Status:** ready-for-agent

- [ ] 非交易日静默退出；交易日按节律执行
- [ ] 同一 `run_id` 重复执行不产生重复推送
- [ ] `replay` 重放任意一期，报告逐字节一致
- [ ] 每次运行写 `RUN` 表（状态、快照哈希、参数版本）
