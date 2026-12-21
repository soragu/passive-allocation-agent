# AGENTS.md — 工作规则

> 文件名用 `AGENTS.md`（行业惯例，agent 会自动读取）。Windows 文件系统大小写不敏感，写成 `agent.md` 指向的是同一个文件。

## 一、每个 issue 开工前：先做环境预检，并向用户确认

**规则**：在写第一行代码之前，把「本 issue 依赖的环境项」列成清单发给用户，逐项确认已就绪（或说明缺失），**得到用户确认后才开始编码**。

不要自己默默试探——上一轮就是因为没先确认 Docker 没起，白白浪费了构建和排查时间。

**通用预检项**（按 issue 相关性取舍，与用户确认）：

- [ ] Oracle：`Test-NetConnection 127.0.0.1 -Port 1521` 为 True，且能连上 `FREEPDB1`
- [ ] 凭据：`ASHARE_DB_PASSWORD` 已设置（不写进仓库）
- [ ] Python 依赖：`pandas` / `pyarrow` / `requests` / `PyYAML` / `oracledb` 可 import
- [ ] 行情源：东财 `push2his`、新浪可达；requests 需 `trust_env=False` 绕开系统代理
- [ ] Git：已在 `issue/<编号>-<slug>` 分支；远端可推（若需用户手动 push，事先说明）
- [ ] 脚本执行策略：如需跑 `.ps1`，用户终端需 `Set-ExecutionPolicy -Scope Process Bypass`
- [ ] 沙箱边界：不能写工作区外路径（如 `~/.ssh`），git 子进程管道可能被限制

**确认格式**（简短，不要写成审讯）：

```
开工 #2 前确认一下环境：
- [ ] Oracle 1521 可达、FREEPDB1 能连
- [ ] ASHARE_DB_PASSWORD 已设
- [ ] 依赖可 import
- [ ] 远端能推（或你手动 push）
都 OK 我就开始，缺哪项告诉我。
```

## 二、每个 issue 开工前：新建分支

**规则**：从最新的 `main` 切一个新分支；实现、提交、验证都在该分支上完成，**不要直接在 `main` 上开发**。

**分支命名**：`issue/<编号>-<短描述>`，全小写、短横线分隔：

- `issue/02-oracle-persistence`
- `issue/03-dca-and-core-satellite`

```powershell
git switch main
git pull --ff-only
git switch -c issue/02-oracle-persistence
```

**完成后的固定步骤**：

1. 全部测试通过：`python tests/test_portfolio.py`、`tests/test_datasource.py`、`tests/test_report.py`、`tests/test_db.py`。
2. 逐条核对 issue 正文里的验收清单，缺一条不算完成。
3. 提交信息引用 issue：`feat(#2): ...`，末尾写 `Closes #2`。
4. 推送分支，合并回 `main`，删除分支。
5. `Closes #N` 会在推送进默认分支时自动关闭 issue；若未自动关闭，手动关闭。

**例外**：仓库级文档与规则（例如本文件）、紧急修复可以直接落在 `main`。

## 三、完成前必须验证

- 不在证明它能工作之前声称完成。
- 至少做三件事：跑测试、跑一次真实命令、把输出贴出来。
- 验收以 issue 正文的 checklist 为准，不以「我觉得写好了」为准。

## 四、提交信息

- 格式：`<type>(#<issue>): <一句话>`，type 取 `feat` / `fix` / `refactor` / `docs` / `test` / `chore`。
- 正文写清「改了什么、为什么、怎么验证」。
- 引用 issue：`Closes #N`（完成）或 `Refs #N`（部分）。

## 五、语言

- 与用户交流、写文档、写注释，一律使用简体中文。
- 代码标识符保持英文。

## 六、环境问题复盘（本项目实测）

> 每遇到一个新的环境问题，补一行进这张表，避免下次重复踩。

| 现象 | 根因 | 处理 |
|---|---|---|
| `WinError 10061 连接被拒绝` | Docker Desktop 没运行 | 启动 `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`；监听器约 90s 后才通 |
| `DPY-6001 Service FREEPDB1 is not registered with the listener` | 监听器先起、PDB 后注册 | 轮询重试，通常再等几十秒 |
| `ProxyError` 连不上 `push2his.eastmoney.com` | requests 读取 Windows 系统代理 | `requests.Session(); session.trust_env = False` 直连 |
| 东财 `push2` 连续请求后断连 | 上游限流/封 IP | 历史行情用 `push2his`；实时列表不要连续拉 |
| 腾讯日线只有 640 根 | `fqkline` 上限 | 长历史用东财 `push2his`（2015 起） |
| `Key is already in use` | 公钥已绑定其他 GitHub 账号 | 为当前账号生成新 key |
| key 已加仍 `Permission denied (publickey)` | 私钥带 passphrase，`BatchMode` 无法解锁 | 去掉 passphrase 或用 ssh-agent |
| `git push` 报 `couldn't create signal pipe` | 沙箱限制子进程管道 | 由用户在终端执行 push |
| `git push` 长时间无输出卡住 | Windows OpenSSH `ssh-agent` 服务已停止（闲置后为 Manual） | `Start-Service ssh-agent`，用 `ssh-add -l` 确认 key 已加载，再 push；沙箱需允许命名管道 |
| `.ps1` 无法加载（`UnauthorizedAccess`） | PowerShell 执行策略 | `Set-ExecutionPolicy -Scope Process Bypass` |
| GitHub API `403 Resource not accessible by PAT` | token 没有 Issues 写权限 | 重新生成 fine-grained PAT，Issues = Read and write |
| `ORA-00922` 出现在 `EXECUTE IMMEDIATE` | PL/SQL 动态 DDL + `q'[...]'` | 改成 SQL 文件普通语句 + Python 逐条执行并忽略 `ORA-00955` |
| `DPY-4009 需要 10 个绑定但只给了 5 个` | MERGE 里位置绑定 `:1` 重复出现 | 改成命名绑定 `:run_id` 等 |
| `pytest` 不存在 | 环境未安装 | 测试用标准库运行器（每个 `tests/test_*.py` 自带 `__main__`） |
| `tempfile` 写文件报 `PermissionError` | 沙箱不允许写 AppData 临时目录 | 测试的临时文件放在仓库 `runs/` 下 |
| `ORA-03050 invalid identifier: "LEVEL" is a reserved word` | 列名用了 Oracle 保留字（`LEVEL`） | 列名改成 `LEVEL_PCT`（`STRATEGY_LEVEL` 表同理注意） |
| `ORA-01745 invalid host/bind variable name` | MERGE 里同名命名绑定（`:add`）出现两次 | 用不同绑定名（`:add_upd` / `:add_ins`） |
| `TypeError: int() argument ... not 'list'`（`RETURNING` 取值） | oracledb 的 `var.getvalue()` 返回 list | `int(pid.getvalue()[0])` |

## 七、当前进度

- 任务清单在 GitHub Issues **#1–#19**（本地副本在 `.scratch/passive-allocation/issues/`；同步脚本 `.scratch/publish_issues.py`）。
- #1–#10 已完成并合入 `main`（GitHub 上已关闭）；#10 清理与基线合入于 `cbb6a41`。
- 2026-12-18：按「**除估值页外旧功能全删重做**」重构；规则见 `docs/strategy-rules.md`，实施规格见 `docs/plan-strategy-spec.md`。
  - 新表 `WATCHLIST` / `PLAN` / `PLAN_FUND` / `STRATEGY_ROUND` / `STRATEGY_LEVEL` / `TRADE_RECORD` 已建成。
  - 待实施票（GitHub **#11–#19**，`ready-for-agent`）：#11 计划页与定投计划向导（**已完成，已合并**）；#12 初始买满与成交确认记账（**已完成，已合并**）；
    #13 偏股轮次：低估开始与金字塔（**已完成，已合并**）；#14 计划生命周期（**已完成，已合并**）；#15 周定投（**已完成，已合并**）；#16 止盈（**已完成，已合并**）；#17 手动再平衡（**已完成，已合并**）；#18 每日检查与推送（**已完成，已合并**）；#19 估值自选（**已完成，已合并**）。
- 2026-12-21：宽基估值页新增「黄金」分组（上海金 / Au99.99，暂无估值；14 只场内黄金 ETF + 47 只场外联接 / 黄金基金；排除黄金股 / 产业 / 货币 ETF），计划选基口径未改（合并提交 `db40613`）。
- 2026-12-21：每日检查计划任务默认时间由 18:00 改为 22:00（蛋卷 `index_eva` 估值晚间才更新，18:00 易因估值日期落后被跳过）；任务已重新注册。
