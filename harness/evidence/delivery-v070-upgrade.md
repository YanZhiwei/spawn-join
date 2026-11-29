# Spec Kit Delivery v0.7.0 安装记录

- feature_id: delivery-v070-upgrade
- phase_id: delivery-v070-upgrade
- base_revision: 87e809f2b8d405c19d9bced4bfda89d018fa430e
- head_revision: working-tree
- working_directory: `C:\Users\YanZh\.local\share\opencode\worktree\86e56b\playful-river`
- recorded_at: 2026-11-29
- result: pass

从起始状态干净的 `main` 工作区，将项目已有的 v0.5.0 Bundle 升至 v0.7.0，并同步缺失的
v0.5.0 安装记录。Windows 使用 Specify CLI 1.4.5（Python 3.11.9）。本次为安装/升级运维动作，
不是 Delivery 运行；持久证据归入 Harness。

## 发布来源

GitHub 于 2026-11-29 03:08（UTC）发布正式版本，Tag `v0.7.0` 指向提交
`7ac73717b27879957b984dfed25c258764706a64`。通过 GitHub CLI 下载 9 个扩展 ZIP、1 个
Bundle ZIP，共 10 个发布资产；全部资产大小和 SHA-256 与 Release 元数据一致。
[上游 Release](https://github.com/YanZhiwei/speckit-delivery/releases/tag/v0.7.0) ·
[标签提交](https://github.com/YanZhiwei/speckit-delivery/commit/7ac73717b27879957b984dfed25c258764706a64)

按[已有 Bundle 的升级步骤](../../docs/development/spec-kit-delivery.md#从已有-bundle-升级)
先备份并在临时项目副本演练，再对目标仓库执行同一套安装命令。三个 Catalog 均固定到
`v0.7.0`，Spec Kit Core 的独立 Catalog 保留原设置。

## 安装与保留核验

| 核验 | 实际结果 |
| --- | --- |
| `specify bundle list --json` 与两份组件 registry | Bundle 为 0.7.0，13 个组件。九个自有扩展与 Feature、Bugfix、Lightweight 三条 Workflow 均为 0.7.0；Bug 按 Bundle 固定为 1.0.1，CLI 1.4.5 实际安装 1.0.2。 |
| 扩展和 Workflow 文件 | 逐一比对 83 个扩展文件与各自的发布 ZIP，另比对 3 份 Workflow YAML 与标签源码。临时副本和目标仓库各 86 个文件逐字节一致。 |
| 发布资产 | 10 个 ZIP 的 SHA-256 全部与 GitHub Release 的 `digest` 一致。 |
| `specify integration install codex` → `use codex` → `use opencode` → `integration status` | 四个命令均退出 0。每个宿主登记 38 个扩展入口（含 alias）；OpenCode 共 48 个命令文件（47 个点号命令 + `sd` alias），Codex 共 48 个 `speckit-*` Skills。两个 `sd` 入口与完整路由正文一致，默认宿主为 OpenCode。 |
| 安装器前后 SHA-256 | 安装前记录 637 个受版本控制的受保护文件。`.specify`、`.opencode`、`.agents` 下共 157 个安装/注册文件按 Bundle 预期更新；636 个受保护文件逐字节保留，唯一有意变化的是重注册 Codex 时刷新的 `.specify/integrations/codex.manifest.json`。 |
| 项目配置哈希 | 8 份 `*-config.yml` 在安装前后哈希不变，值见下表。 |
| 宿主文件诊断 | 22 个已定制受管文件（9 个 OpenCode + 13 个共享 Spec Kit），缺失文件、无效清单路径、未检查清单均为 0。`extensions.yml` 保留 `auto_execute_hooks: false`；扩展 Hook 已登记但不会自动执行。 |

安装前后保持不变的项目配置：

| 文件 | SHA-256 |
| --- | --- |
| `delivery-config.yml` | `067331351a3dbda9e7ed5786548bff9a10a7a1df4fd98e78810367d228d2f79e` |
| `decision-config.yml` | `908a528318676037281149ff91f41c49a1238e0019d57c06b4a0d53779dd5b71` |
| `quality-config.yml` | `be8f9afb12c82ead8d344c434ec5ab8a3cd32fa9fcd76ae04cc5cfc30b0f9050` |
| `ralph-config.yml` | `c8c807daba23540dc1041173ac02dd7d48ce7d0ac434cf26de5194f7605c9e29` |
| `docs-sync-config.yml` | `5b959cd53c127ddda4aeaff0aa38c86a1232ba427f630e88f5973afbe2035cde` |
| `diagram-config.yml` | `b6099db7aa6c7335cc9625b1e41d2886722579ad1f7b7031fc67c4ba906405d7` |
| `evidence-config.yml` | `925c10e88a13d469823a98e124363c643e87658e77f646adcfbfdb1ca0688ab2` |
| `simplify-config.yml` | `3fed6893f8d45aae3ec32708ceb3ccbd504fe76afc1fae7e50f50a67bb4b30df` |

## 版本差异

v0.5.0 于 2026-11-26 安装，但该次变更随 `811f665` 一并提交，安装指南与 ADR-0004 未同步，
且 Codex 登记被移除。本次升级前按实际 registry、`.specify/extensions.yml`、命令面和组件
文件核对，确认磁盘上确为 v0.5.0，但没有可复用的同次安装证据。v0.7.0 发布说明只新增引导
安装脚本；主要行为变化来自 v0.6.0 的阶段阅读复核、工件语言、审批来源和仓库 CI 证据要求。

## 行为验证

| 命令或场景 | 工作目录 | 退出码 | 实际结果 |
| --- | --- | ---: | --- |
| `python -B -m unittest -v scripts/test_delivery_runtime.py`，使用固定标签源码 | 标签源码目录 | 0 | 46 项通过（197.313s）。 |
| `python -B scripts/test_runtime_install.py --project <rehearsal>` | 标签源码目录 | 0 | 安装态 init/resume、嵌套 ADR/已批准配套文档检查点、SHA 绑定 Quality 与新鲜度 smoke 通过。 |
| `python -B -m unittest -v scripts/test_delivery_outcome.py` | 标签源码目录 | 0 | 11 项通过（30.588s）。 |
| `python -B -m unittest -v scripts/test_bootstrap_sd.py` | 标签源码目录 | 0 | 5 项通过（0.025s）。 |

安装的 `delivery_runtime.py`、`delivery_outcome.py` 和 `delivery_tasks.py` 与固定 Tag 源码
逐字节一致。

## 项目检查

以下命令均从仓库根运行。

| 命令 | 退出码 | 结果 |
| --- | ---: | --- |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check docs` | 0 | 214 份共享 Markdown，0 份本地 Feature 文件，1046 个本地链接通过。 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check governance` | 0 | 9 个 Distribution 覆盖一致；0 错误，3 条既有 warning（历史证据时效）。 |
| `pwsh -NoProfile -File scripts/test-pr-evidence.ps1`，UTF-8 控制台 | 0 | 45 个发布证据场景全部通过。默认 CP936 控制台会把 Git 输出的中文限制标题解码错，改用 `[Console]::OutputEncoding = UTF8` 后复跑通过；CI 使用 UTF-8，不受影响。 |
| `git diff --check` | 0 | 空白检查通过；Git 对安装文件提示 LF→CRLF 的既有换行转换警告。 |

## Limitations

安装阶段的验证覆盖本机安装、两个宿主的命令登记及离线 Git 场景。本机没有 Codex CLI，
Codex 只验证了项目入口登记和文件内容，未做真实 Codex 会话。真实模型 Workflow、Ralph 和
业务包质量矩阵未在本机运行；发布 PR 的远端 CI 结果在该 PR 的 Checks 中单独核对。
本机控制台代码页为 936，直接运行 `test-pr-evidence.ps1` 会因中文标题解码失败；该检查在
UTF-8 控制台下通过，远端 CI 使用 UTF-8。
