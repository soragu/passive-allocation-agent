# AGENTS.md — 工作规则

> 文件名用 `AGENTS.md`（行业惯例，agent 会自动读取）。Windows 文件系统大小写不敏感，写成 `agent.md` 指向的是同一个文件。

## 一、每个 issue 开工前必须新建分支

**规则**：每个 issue 开始实现前，从最新的 `main` 切一个新分支；实现、提交、验证都在该分支上完成，**不要直接在 `main` 上开发**。

**分支命名**：`issue/<编号>-<短描述>`，全小写、短横线分隔：

- `issue/02-oracle-persistence`
- `issue/03-dca-and-core-satellite`

**开工前的固定步骤**：

```powershell
git switch main
git pull --ff-only
git switch -c issue/02-oracle-persistence
```

**完成后的固定步骤**：

1. 全部测试通过：`python tests/test_portfolio.py`、`python tests/test_datasource.py`、`python tests/test_report.py`。
2. 逐条核对 issue 正文里的验收清单，缺一条不算完成。
3. 提交信息引用 issue：`feat(#2): ...`，末尾写 `Closes #2`。
4. 推送分支，合并回 `main`，删除分支。
5. `Closes #N` 会在推送进默认分支时自动关闭 issue；若未自动关闭，手动关闭。

**例外**：仓库级文档与规则（例如本文件）、紧急修复可以直接落在 `main`；其余一律走分支。

## 二、完成前必须验证

- 不在证明它能工作之前声称完成。
- 至少做三件事：跑测试、跑一次真实命令、把输出贴出来。
- 验收以 issue 正文的 checklist 为准，不以「我觉得写好了」为准。

## 三、提交信息

- 格式：`<type>(#<issue>): <一句话>`，type 取 `feat` / `fix` / `refactor` / `docs` / `test` / `chore`。
- 正文写清「改了什么、为什么、怎么验证」。
- 引用 issue：`Closes #N`（完成）或 `Refs #N`（部分）。

## 四、语言

- 与用户交流、写文档、写注释，一律使用简体中文。
- 代码标识符保持英文。

## 五、当前进度

- 任务清单在 GitHub Issues #1–#8（本地副本在 `.scratch/passive-allocation/issues/`）。
- #1（骨架 + 取数 + 首份报告）已完成并合入 `main`；从 **#2 起**执行上面的分支规则。
