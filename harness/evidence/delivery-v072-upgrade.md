# Spec Kit Delivery v0.7.2 安装记录

- feature_id: delivery-v072-upgrade
- phase_id: delivery-v072-upgrade
- base_revision: 8345687099713c8e279ccbc7880ae00f4fbd0c3c
- head_revision: af852b7c64a0446c28968794a4961527470adac1
- reviewed_head: bd88a9babfc05521426b80316e88b6b2b4a1958d
- original_pr_head: 4a7e2bfa5e4abed285fdd0d13e588ba1784d8da7
- pull_request: 121
- working_directory: `D:\Repos\Github\spawn-join`
- recorded_at: 2026-12-03
- result: pass

本次从项目已有的 Bundle v0.7.0 升级到 v0.7.2，并恢复 Codex 与 OpenCode
双宿主入口。这是安装/升级运维动作，不是 Delivery 运行；持久证据归入 Harness。
本次变更已在最新 `origin/main` 上完成本地验证，并通过 PR #121 的 CI 后以
squash 方式合并。没有删除已有的本地 Delivery 运行记录。

## 发布来源

GitHub 于 2026-12-03 12:48:47（UTC）发布正式版本，Tag `v0.7.2`。Release
元数据显示 10 个 ZIP 资产；下载到仓库忽略的临时目录后，SHA-256 与 Release
元数据全部一致：

| 资产 | 大小（字节） | SHA-256 |
| --- | ---: | --- |
| `decision-0.7.2.zip` | 5176 | `c7d8102ab05ebafb48dda6e3f38801699795a2d2933364e2bc8a21bc72fd3c11` |
| `delivery-0.7.2.zip` | 189768 | `aa49c56583eb290f932500d0759064da7ddb6cbd768facc04e61920ea4af17fa` |
| `diagram-0.7.2.zip` | 5787 | `9e47b0eac44eb17336830cadcc1c4f4d6d472af8ba60fe2acc889f6e337aa230` |
| `docs-sync-0.7.2.zip` | 13860 | `6fd73fc629329088ccf88533a718ff9f42d6005e3cfa81a70f408ceb5357fe81` |
| `evidence-0.7.2.zip` | 6616 | `580254333e8a59b57fbef2bb844d1c9b2aed92ab6f73eb4dabfbca285c2effbc` |
| `quality-0.7.2.zip` | 7836 | `72e87bd8510751cf8a628edaa97434bb156e0fe06e9a4579f04227b48358602d` |
| `ralph-0.7.2.zip` | 21104 | `096930e4ba2a81def020fa631d187157409f78ee2e6c30ed30e872d0a5306446` |
| `review-0.7.2.zip` | 14570 | `c8036e3cb8a0ffabb9759ac581d10f3f8c597b981e79ed594665cb705daf4d58` |
| `simplify-0.7.2.zip` | 6370 | `4b49f1484ebaced71428df3a390e9626f7c9867f9090a4f80acde4eb1857df84` |
| `speckit-delivery-0.7.2.zip` | 1158 | `836e771c4417d6d32bb01b685b41380e65d908c3b5555e8011373c7d1067f586` |

## 安装过程

本机原有用户级 `specify.exe` 启动时返回 `Failed to canonicalize script path`，
且用户级 uv 状态目录不可用。因此使用官方 `specify-cli` `1.4.7`，通过隔离的
uv 管理 Python 3.12.11 和仓库临时缓存运行同一套项目升级命令：

```powershell
specify extension catalog remove speckit-delivery
specify extension catalog add `
  https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.7.2/catalogs/extensions.json `
  --name speckit-delivery --install-allowed
specify workflow catalog remove 0
specify workflow catalog add `
  https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.7.2/catalogs/workflows.json `
  --name speckit-delivery
specify bundle catalog remove speckit-delivery
specify bundle catalog add `
  https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.7.2/catalogs/bundles.json `
  --id speckit-delivery --policy install-allowed
specify bundle update speckit-delivery
specify integration install codex
specify integration use codex
specify integration use opencode
```

实际执行通过 `uvx --managed-python --python 3.12 --from "specify-cli>=1.2.3"
specify` 调用；Catalog、Bundle、Workflow 和两套宿主入口均由安装器刷新。
没有使用 `init --force`，没有手工编辑生成命令或 Bundle registry。

## 安装与保留核验

| 核验 | 实际结果 |
| --- | --- |
| `specify version` | Specify CLI 1.4.7，Python 3.12.11，Windows AMD64。 |
| `specify bundle list --json` | Bundle 为 0.7.2，共 13 个组件：10 个扩展和 3 条 Workflow。Bug 按 Bundle pin 为 1.0.1，实际安装补丁为 1.0.2。 |
| 组件文件和 Catalog | 9 个 Delivery 扩展、Bug、3 条 Workflow，以及三类 Catalog 均解析为 v0.7.2；新运行时文件 `delivery_git_policy.py` 和 `delivery_workflow.py` 已安装。 |
| Codex 入口 | 48 个 `speckit-*` Skills，`.agents/skills/speckit-sd/SKILL.md` 的版本为 0.7.2；另保留项目固定的 `fireworks-tech-graph`。 |
| OpenCode 入口 | 48 个命令文件，包括 47 个点号原生命令和 `sd` alias。 |
| `specify integration status` | 默认 OpenCode；已安装 OpenCode、Codex；缺失文件 0、无效 manifest 路径 0、未检查 manifest 0。9 个 OpenCode、9 个 Codex 和 13 个共享文件被识别为已有定制并被保留。 |
| 项目配置 | 8 份项目 `*-config.yml` 相对当前 `HEAD` 均未变化；`.specify/extensions.yml` 的 `auto_execute_hooks: false` 保留。 |
| 本地运行记录 | 起始时已存在的 `.specify/bugs/` 和 `.specify/delivery/` 运行记录保留，未把安装记录放入 Delivery run。 |

安装后保持不变的项目配置：

| 文件 | SHA-256 |
| --- | --- |
| `decision-config.yml` | `908a528318676037281149ff91f41c49a1238e0019d57c06b4a0d53779dd5b71` |
| `delivery-config.yml` | `067331351a3dbda9e7ed5786548bff9a10a7a1df4fd98e78810367d228d2f79e` |
| `diagram-config.yml` | `b6099db7aa6c7335cc9625b1e41d2886722579ad1f7b7031fc67c4ba906405d7` |
| `docs-sync-config.yml` | `5b959cd53c127ddda4aeaff0aa38c86a1232ba427f630e88f5973afbe2035cde` |
| `evidence-config.yml` | `925c10e88a13d469823a98e124363c643e87658e77f646adcfbfdb1ca0688ab2` |
| `quality-config.yml` | `b8d0b8ac487d172561bb87c39635d13fe0ad2c430fecbfcb78e6d4a55e186049` |
| `ralph-config.yml` | `c8c807daba23540dc1041173ac02dd7d48ce7d0ac434cf26de5194f7605c9e29` |
| `simplify-config.yml` | `3fed6893f8d45aae3ec32708ceb3ccbd504fe76afc1fae7e50f50a67bb4b30df` |

## v0.7.2 关注点

本版新增首次配置引导、非空项目 Core 初始化授权和非交互 Workflow 启动器；
新安装的 Delivery/Ralph 默认使用 `ephemeral`，升级沿用项目现有配置。修复包括
Ralph 只提交任务获准路径、切片回执校验、Doctor 定位已安装 Docs Sync 模板，
以及 Handoff 按字面 UTF-8 写入并校验草稿字节。本项目现有
`artifact_policy: ephemeral`、Ralph 本地证据根和项目配置均保留。

## 项目验证

以下验证从仓库根运行：

| 命令或场景 | 退出码 | 实际结果 |
| --- | ---: | --- |
| `specify version`、`bundle list --json`、`integration status` | 0 | CLI、Bundle、双宿主入口和 manifest 状态符合上表。 |
| `Get-FileHash -Algorithm SHA256` | 0 | 10 个 v0.7.2 Release ZIP 全部匹配。 |
| `git diff --check origin/main...HEAD` | 0 | 通过。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check docs` | 0 | 在干净 worktree 中通过；224 个共享 Markdown 文件、1064 个本地链接已检查。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check governance` | 0 | 在干净 worktree 和临时 `UV_CACHE_DIR` 中通过；保留 1 条既有历史证据 freshness warning。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check static` | 0 | 在隔离 uv 缓存环境中通过。 |
| `pwsh -NoProfile -File scripts/test-pr-evidence.ps1` | 0 | 45 个 PR 证据与 Close 场景通过。 |

## 限制

本次验证覆盖 Release 资产、Bundle 安装、Catalog、两套宿主入口、项目配置保留、
干净 worktree 质量门禁和 PR 证据回归；没有运行真实模型 Workflow、Ralph 任务提交
或业务包质量矩阵。最终治理检查保留 1 条来自 `delivery-v022-upgrade.md` 的历史
freshness warning，
不属于本次升级差异。用户级 CLI 与 uv 隔离目录的修复已在本机独立验证；本记录不
修改既有本地 Delivery 运行记录。

## PR / CI / 合并观察

- `pull_request`: `https://github.com/YanZhiwei/spawn-join/pull/121`
- `original_pr_head`: `4a7e2bfa5e4abed285fdd0d13e588ba1784d8da7`
- CI run: `47133428383`；29 项检查全部成功，最终 `Quality Gate` 和
  `Governance and gate regression` 均通过。
- 合并方式：按项目 `merge_policy.final: squash` 执行；`merged_at`：
  `2026-12-03T15:05:47Z`。
- `merged_revision`: `af852b7c64a0446c28968794a4961527470adac1`
- 合并后 `main` 与 `origin/main` 均为 `af852b7c64a0446c28968794a4961527470adac1`；
  远端源分支已删除。
- CI 早期失败仅涉及证据字段兼容性和 squash 后历史记录指针；修复均限制在
  Harness 元数据，未改变业务代码，最终 required checks 全部通过。
