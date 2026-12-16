# Spec Kit Delivery v0.10.1 安装记录

- feature_id: delivery-v0101-upgrade
- phase_id: delivery-v0101-upgrade
- base_revision: a0d7bb34e24e80915aeda62307d13814626ace58
- head_revision: a0d7bb34e24e80915aeda62307d13814626ace58
- working_directory: `D:\Repos\Github\spawn-join`
- recorded_at: 2026-12-16
- result: pass
- status: delivered
- environment: Windows，Specify CLI 1.5.0，Python 3.12.11，Bundle 最低 CLI 1.2.3

本次是安装操作，不是 Delivery Run。通过正式发布的 Bundle 将 SpawnJoin 从 v0.9.0 升至
v0.10.1：先在同一提交的隔离 Git worktree 演练，再更新当前工作区。`head_revision` 是安装前
的 Git HEAD；安装后的受管文件变化与本次文档更新已由
[PR #142](https://github.com/YanZhiwei/spawn-join/pull/142) 合入 `main`。

发布说明见 [v0.10.1 Release](https://github.com/YanZhiwei/speckit-delivery/releases/tag/v0.10.1)。
本次新增 Feature `task_closure_mode` 的 `batch` 与 `per-task` 模式、实现提交审计和当前候选
闭环检查。新项目默认 `batch`；已有配置缺少该键时继续 `per-task`，本项目未显式配置
`task_closure_mode`，因此保持既有逐任务闭环。随包还新增初始化模板与 Docs Sync 项目文档
模板，Close 增加决策状态记录，Reviewer 增加治理可追溯性要求；项目已有显式配置和核心模板
定制保留，`skill_routes`、`method_adapters`、`requirement_test_gate` 仍保持缺省。

## 安装命令

Windows 上通过 Specify CLI 1.5.0 执行。`workflow catalog remove 0` 对应升级前唯一的
`speckit-delivery` Workflow Catalog。

```powershell
$base = 'https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.10.1/catalogs'
specify extension catalog remove speckit-delivery
specify extension catalog add "$base/extensions.json" --name speckit-delivery --install-allowed
specify workflow catalog remove 0
specify workflow catalog add "$base/workflows.json" --name speckit-delivery
specify bundle catalog remove speckit-delivery
specify bundle catalog add "$base/bundles.json" --id speckit-delivery --policy install-allowed
specify bundle update speckit-delivery
specify integration use codex
specify integration use opencode
```

## 验证

| 检查 | 退出码 | 实际结果 |
| --- | ---: | --- |
| 下载 10 个发布 ZIP，核对 SHA-256 与大小 | 0 | 全部资产与 GitHub Release 元数据一致。 |
| 隔离 worktree 演练（同提交） | 0 | Bundle 更新、双宿主刷新和受管文件变化与正式安装一致；项目配置哈希不变。 |
| 目标仓库 `specify bundle list --json` | 0 | Bundle 0.10.1、10 个扩展和 3 条 Workflow，共 13 个组件；Bug pin 1.0.1，CLI 实际安装 1.0.2。 |
| 安装负载与固定发布对照 | 0 | 九个发布扩展的 120 个文件与 ZIP 逐字节相同；三条 Workflow 与 v0.10.1 Tag 逐字节相同。8 个项目自有的 `*-config.yml` 不属于发布负载，按原样保留。 |
| 受保护文件哈希核对 | 0 | 安装器更新 91 个受版本控制文件的内容并新增 12 个受管模板文件；8 份项目 `*-config.yml` 与 `.specify/extensions.yml` 哈希不变，项目源码、脚本、测试和核心模板定制逐字节保留。 |
| `specify integration status` 与入口检查 | 0 | 升级前后输出相同：Codex 与 OpenCode 各 49 个项目入口，OpenCode 仍为默认宿主；0 个缺失受管文件、0 个无效清单路径；29 个受管文件保留既有定制提示（9 个 OpenCode、9 个 Codex、11 个共享基础设施）。 |
| 扩展 Hook 设置 | - | `.specify/extensions.yml` 未变化，`auto_execute_hooks: false` 保持。 |
| `py -3 .specify/extensions/delivery/scripts/delivery_runtime.py status --json` | 0 | 升级前后均为 47 条运行状态；15 条完整状态记录新增 `task_closure_mode: per-task`，其余字段与 32 条摘要记录不变。 |
| `git diff --check` | 0 | 通过。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check docs`，隔离 worktree | 0 | 236 份共享 Markdown 与 1,113 个本地链接通过。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check governance`，隔离 worktree | 0 | 零错误；保留 4 条历史证据新鲜度警告（v0.2.2、v0.7.2、v0.7.3、v0.9.0），与升级前相同。 |
| 同两项检查，目标工作区 | 1 | 两项检查均报告既有本地未跟踪草稿 `.specify/delivery/channel-snapshot-base-model-20261202/pull-request.md` 第 30 行缺少同目录 `evidence.md`；升级前已存在，草稿按原样保留。治理检查另有上述 4 条历史警告。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check static` | 0 | 0 个失败检查。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check structure` | 0 | 0 错误。 |

安装产生的受管变化集中在 `.specify/extensions/`、`.specify/workflows/`、
`.specify/integrations/`、`.opencode/commands/`、`.agents/skills/` 以及 Catalog、registry 和
Bundle 记录。新增受管文件为 `.specify/extensions/delivery/templates/init/` 下 2 个模板和
`.specify/extensions/docs-sync/templates/project-docs/` 下 10 个项目文档模板；OpenCode 现有
48 个点号命令加 `sd` alias，Codex 现有 49 个 `speckit-*` Skills，另保留项目固定的
`fireworks-tech-graph`。

`delivery-0.10.1.zip` 的发布 SHA-256 为
`34797de9c31242f9b6ab69745589d810f9fd4b9b48115bef9ac8cea94d4558ba`。

## Limitations

- 本次只覆盖安装、双宿主注册、发布负载、配置与本地记录保留及只读运行状态；没有运行
  真实模型 Workflow、Ralph 循环或业务包测试矩阵。安装探针通过不等于真实宿主交付通过。
- `task_closure_mode` 保持已有项目的 `per-task` 默认行为；切换为 `batch` 属于项目配置
  变更，须由维护者明确决定并重新验证，本次升级未启用。
- 新增的初始化与 Docs Sync 项目文档模板仅作为随包受管模板安装，未自动应用或覆盖项目
  现有文档、配置与核心模板定制。
- 隔离 worktree 的 `-Check docs`、`-Check governance`、`-Check structure` 与 `-Check static`
  全部通过。目标工作区的文档与治理检查仍有升级前既有的本地未跟踪草稿缺链问题
  （`.specify/delivery/channel-snapshot-base-model-20261202/pull-request.md` 第 30 行引用
  缺失的 `evidence.md`），本次未修改该草稿。
- 隔离演练使用 Git worktree，不验证用户级旧入口或其他项目。

## PR、CI 与合并结果

- `pull_request`: [SpawnJoin #142](https://github.com/YanZhiwei/spawn-join/pull/142)
- `original_pr_head`: `64c9c631ca8c65711e46a497370e2a4e920eaa76`
- `ci_run`: [Quality 49806933882](https://github.com/YanZhiwei/spawn-join/actions/runs/49806933882)，29 项作业全部通过
- `merged_revision`: `d5508f183637b835ec3828838468bb83057dcb3a`
- `merged_at`: `2026-12-16T14:03:48Z`
- `observed_at`: `2026-12-16T14:04:11Z`（GitHub API 响应时间）

提交、推送和创建 PR 经维护者授权；#142 已按 squash 方式合并到 `main`。合并提交的文件树与
通过 CI 的源提交 `64c9c63` 相同，`chore/delivery-v0101-upgrade` 源分支已删除。本节随记录
PR 回填。
