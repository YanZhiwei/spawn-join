# Spec Kit Delivery v0.9.0 安装记录

- feature_id: delivery-v090-upgrade
- phase_id: delivery-v090-upgrade
- base_revision: cc128a5755e2ca48cd10ac82c116342ae36c9ca6
- head_revision: cc128a5755e2ca48cd10ac82c116342ae36c9ca6
- working_directory: `D:\Repos\spawn-join`
- recorded_at: 2026-12-13
- result: pass
- status: delivered
- environment: Windows，Specify CLI 1.5.0，Python 3.13.9，Bundle 最低 CLI 1.2.3

本次是安装操作，不是 Delivery Run。通过正式发布的 Bundle 将 SpawnJoin 从 v0.7.3 升至
v0.9.0，跨过 v0.7.4、v0.7.5、v0.8.0、v0.8.1 和 v0.8.2。先在同一提交的隔离 Git worktree
演练，再更新当前工作区。`head_revision` 是安装前的 Git HEAD；安装后的受管文件变化与本次
文档更新经 [PR #139](https://github.com/YanZhiwei/spawn-join/pull/139) 合入 `main`。

发布说明见 [v0.9.0 Release](https://github.com/YanZhiwei/speckit-delivery/releases/tag/v0.9.0)。
新增的 `skill_routes`、`method_adapters` 和 `requirement_test_gate` 都是可选配置：缺少
`skill_routes` 时按 `provider: builtin`，缺少 `requirement_test_gate` 时按 `required`，
因此本次升级不改变项目既有交付行为，也不引入成熟 Skill 或截图 observe。

## 安装命令

Windows 上通过 Specify CLI 1.5.0 执行。`workflow catalog remove 0` 对应升级前唯一的
`speckit-delivery` Workflow Catalog。

```powershell
$base = 'https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.9.0/catalogs'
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
| 目标仓库 `specify bundle list --json` | 0 | Bundle 0.9.0、10 个扩展和 3 条 Workflow，共 13 个组件；Bug pin 1.0.1，CLI 实际安装 1.0.2。 |
| 安装负载与固定发布对照 | 0 | 九个发布扩展的 108 个文件与 ZIP 逐字节相同；三条 Workflow 与 v0.9.0 Tag 逐字节相同。 |
| 受保护文件哈希核对 | 0 | 886 个受版本控制文件中，101 个文件内容更新、26 个文件新增；其中 4 个项目文档/记录与 6 份 Spec Kit 根元数据为本次显式变化，其余为安装器受管入口与负载。另有 55 个文件被安装器以与已提交 blob 相同的字节重写（仅工作区行尾差异），Git 内容不变；项目源码、脚本、测试和 8 份 `*-config.yml` 逐字节保留。 |
| `specify integration status` 与入口检查 | 0 | 升级前后输出相同：Codex 与 OpenCode 各 49 个项目入口，OpenCode 仍为默认宿主；0 个缺失受管文件、0 个无效清单路径；31 个受管文件保留既有定制提示。 |
| 扩展 Hook 设置 | - | `.specify/extensions.yml` 未变化，`auto_execute_hooks: false` 保持。 |
| `py -3 .specify/extensions/delivery/scripts/delivery_runtime.py status --json` | 0 | 升级前后的 44 条运行状态输出逐字节相同。 |
| `git diff --check` | 0 | 通过。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check docs` | 0 | 文档与链接检查通过。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check governance` | 0 | 零错误；历史证据新鲜度警告与升级前相同。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check static` | 1 | 本机未安装 PSScriptAnalyzer 1.25.0，检查无法执行；本次未改动 PowerShell 源码。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check structure` | 0 | 0 错误。 |

安装产生的受管变化集中在 `.specify/extensions/`、`.specify/workflows/`、
`.specify/integrations/`、`.opencode/commands/`、`.agents/skills/` 以及 Catalog、registry 和
Bundle 记录。新增入口为 `.opencode/commands/speckit.delivery.skill.md` 与
`.agents/skills/speckit-delivery-skill/SKILL.md`；OpenCode 现有 48 个点号命令加 `sd` alias，
Codex 现有 49 个 `speckit-*` Skills，另保留项目固定的 `fireworks-tech-graph`。

`delivery-0.9.0.zip` 的发布 SHA-256 为
`cff096cc5c6a7682c67d9b40287cfd2008c984a96dd9d17ff9b239ad0537e93e`。

## Limitations

- 本次只覆盖安装、双宿主注册、发布负载、配置与本地记录保留及只读运行状态；没有运行
  真实模型 Workflow、Ralph 循环或业务包测试矩阵。安装探针通过不等于真实宿主交付通过。
- `-Check docs`、`-Check governance` 和 `-Check structure` 通过；`-Check static` 因本机缺少
  PSScriptAnalyzer 1.25.0 无法执行，未改动 PowerShell 源码。
- 上游 v0.8.0 的成熟 Skill 路由、可选 Playwright observe 与截图能力没有被启用；项目保持
  `builtin` 方法与原生 Simplify/observe，启用须另经项目评审。
- `.specify/extensions/.cache/`、`.specify/workflows/.cache/` 和 `.specify/.workflow-install.lock`
  是安装器本地状态，按项目约定不提交；本次把这三项加入 `.specify/.gitignore`，避免后续
  交付因未跟踪的安装缓存被判为脏工作区。
- 隔离演练使用 Git worktree，不验证用户级旧入口或其他项目。

## PR、CI 与合并结果

- `pull_request`: [SpawnJoin #139](https://github.com/YanZhiwei/spawn-join/pull/139)
- `original_pr_head`: `32cd421d25db3b5e5d0d13d9ebb0fd97b23e43cd`
- `ci_run`: [Quality 49059687148](https://github.com/YanZhiwei/spawn-join/actions/runs/49059687148)，29 项作业全部通过
- `merged_revision`: `d70e9550fb25d423969f27176c9d99309c7879d7`
- `merged_at`: `2026-12-13T03:13:56Z`
- `observed_at`: `2026-12-13T03:14:20Z`（GitHub API 响应时间）

提交、推送和创建 PR 经维护者授权；#139 已按 squash 方式合并到 `main`。合并提交的文件树与通过
CI 的源提交 `32cd421` 相同，`chore/delivery-v090-upgrade` 源分支已删除。本节随记录 PR 回填。
