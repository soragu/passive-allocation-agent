# 05: 微信推送（双通道 + 幂等）

**What to build:** 把报告推到微信：PushPlus 为主通道，企业微信机器人为降级；失败重试；`push_id = run_id + content_hash` 幂等——内容没变时重复触发不重复推送。

**Blocked by:** 03, 04

**Status:** ready-for-agent

- [ ] 正常路径能收到微信推送，内容为报告全文
- [ ] 主通道失败时自动切换降级通道
- [ ] 同 `run_id` + 同 `content_hash` 重复触发不重复推送
- [ ] 推送失败有重试与 `ALERT` 记录
