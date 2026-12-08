# Spec Kit Delivery v0.7.3 安装记录

- feature_id: delivery-v073-upgrade
- phase_id: delivery-v073-upgrade
- base_revision: a72bbadeded65af21cd8947639ba8120cd5d77b1
- head_revision: a72bbadeded65af21cd8947639ba8120cd5d77b1
- working_directory: `D:\Repos\Github\spawn-join`
- recorded_at: 2026-12-08
- result: pass
- status: delivered

本次通过正式发布的 Bundle 将 SpawnJoin 从 v0.7.2 升至 v0.7.3。先在同一提交的临时
检出中演练，再更新当前工作区。`head_revision` 是安装时的 Git HEAD，安装变更保存在工作区。

v0.7.3 的 Explore 先记录讨论类型和有证据支持的现有实现，再把外部参考对应到具体差距。
新能力、新机制及架构或机制变更需要提供架构方向对比。新功能或架构的设计讨论进入 Feature
调研并使用现有范围审批。发布来源见 [v0.7.3 Release](https://github.com/YanZhiwei/speckit-delivery/releases/tag/v0.7.3)。

## 安装命令

Windows 上通过 Specify CLI 1.4.7 执行。`workflow catalog remove 0` 对应升级前唯一的
`speckit-delivery` Workflow Catalog。

```powershell
$base = 'https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.7.3/catalogs'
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
| 下载发布 ZIP 并核对 SHA-256 与大小 | 0 | 全部 10 个 ZIP 与 GitHub Release 元数据一致。 |
| 隔离检出和目标仓库执行 Bundle 更新 | 0 | `specify bundle list --json` 确认 Bundle 0.7.3、10 个扩展和 3 条 Workflow。Bug pin 为 1.0.1，Specify CLI 实际安装随包补丁 1.0.2。 |
| 安装负载与固定发布对照 | 0 | 九个发布扩展的 85 个文件与 ZIP 逐字节相同，三条 Workflow 与 v0.7.3 Tag 逐字节相同。 |
| `specify integration status` 与入口检查 | 0 | Codex 和 OpenCode 各 48 个项目入口，OpenCode 仍是默认宿主。无缺失受管文件、无效清单路径或未检查清单。29 个受管文件仍显示既有定制提示，计数与升级前相同。 |
| 项目文件哈希核对 | 0 | 目标仓库 1,854 个受保护文件逐字节保留，涵盖八份项目配置、核心模板与脚本、本地 Specs、Bug 和 Delivery 记录。Delivery/Ralph 仍使用 `ephemeral`，扩展 Hook 自动执行仍关闭。 |
| `py -3 .specify/extensions/delivery/scripts/delivery_runtime.py status --json` | 0 | 升级前后的 44 条运行状态输出逐字节相同，包含历史运行原有的状态诊断。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check docs`，隔离检出 | 0 | 核对 230 份共享 Markdown 与 1,086 个本地链接。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check governance`，隔离检出 | 0 | 零错误。保留两条历史证据新鲜度警告，分别来自 `delivery-v022-upgrade.md` 和 `delivery-v072-upgrade.md`。 |
| 同两项检查，目标工作区 | 1 | 两项检查均报告同一条本地 PR 草稿的缺失链接。治理检查还报告上述两条历史警告。 |
| `git diff --check`，目标工作区 | 0 | 通过。 |

`delivery-0.7.3.zip` 的发布 SHA-256 为
`8cb826562ce50129d970944f132744adc9c89fa5b47fda47ab5669fbce418aa9`。

## Limitations

本次覆盖安装、双宿主注册、发布负载、配置与本地记录保留、只读运行状态。真实模型 Workflow、
Ralph 执行和业务包测试矩阵未运行。目标工作区的历史未跟踪 PR 草稿
`.specify/delivery/channel-snapshot-base-model-20261202/pull-request.md` 第 30 行引用同目录下
缺失的 `evidence.md`。升级前的治理检查已复现，草稿按原样保留。

隔离检出的首轮治理检查因本记录给 `result` 加了说明而失败。修正为 `pass` 后复跑通过。

## PR、CI 与合并结果

- `pull_request`: [SpawnJoin #133](https://github.com/YanZhiwei/spawn-join/pull/133)
- `original_pr_head`: `d8248b429ce868cc97cc250d0aebac279d7a0fa1`
- `ci_run`: [Quality 48089642231](https://github.com/YanZhiwei/spawn-join/actions/runs/48089642231)，源提交的 29 项作业全部通过，包含 Governance and gate regression 与 Quality Gate。
- `merged_revision`: `a0fd8b58493fd0e08e4b21f4741076d392ce77d8`
- `merged_at`: `2026-12-08T15:13:18Z`
- `observed_at`: `2026-12-08T15:13:45Z`（GitHub API 响应时间）

#133 按已授权的 squash 方式合并到 `main`。已从 GitHub 读取合并结果并取回 `origin/main`，
确认合并提交可达，其 Git 文件树与通过 CI 的源提交完全相同。
