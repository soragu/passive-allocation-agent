# 01: 骨架 + 行情取数 + 首份再平衡报告

**What to build:** 一条命令，从「目标配置 + 持仓 + 现金」生成首份再平衡报告（Markdown 落盘）。这是整个系统的 tracer bullet：把已完成的纯函数、ETF 行情取数、报告渲染串成一条能跑通的路径。

包含：项目骨架（`src/` 分层、配置加载、依赖锁定）、ETF 行情取数（新浪 `etf_hq_fund` 列表 + 东财 `push2his` 历史日线，带缓存与重试）、调用 `src/portfolio` 纯函数算漂移与再平衡清单、渲染 Markdown。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] 一条命令可生成 `report.md`，含：账户总值、各标的当前/目标权重、漂移、再平衡清单（卖/买、金额、份额）
- [ ] 行情取数失败时明确报错并退出，不产出空报告
- [ ] 相同输入重复运行，报告内容一致
- [ ] 有单测覆盖行情解析与报告渲染（用固定响应，不调真实网络）
