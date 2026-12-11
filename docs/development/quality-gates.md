# Python Quality Gates

本文件拥有质量工具、命令、失败终态和 CI 的运行说明。业务行为和架构/DRY 审查仍由
Spec、Plan、Tasks 和人工 Standards Review 负责；机械检查不能代替审批或标准审查。

## Tools and ownership

| Check | Owner | Failure condition |
|---|---|---|
| 代码排版 | Black，88 列，Python 3.11 目标 | `--check` 发现需要重新格式化 |
| import 分组/排序 | isort，Black profile，88 列 | `--check-only` 发现差异 |
| 错误和复杂度 | Ruff E4/E7/E9/F/B/UP/T20/C90/PLR0912 | 任何启用规则违反；复杂度上限 10，分支上限 12 |
| 类型 | Pyright strict，Python 3.11 / All | 类型诊断导致非零退出 |
| 契约测试 | pytest，各包 `tests/` | 失败、收集错误或零测试（pytest exit 5） |
| 包产物 | uv build、隔离 wheel 安装、pip check、isolated import | 任一步失败或缺少 wheel/sdist |
| 文档 | 本地 Markdown 链接和标题锚点、尾随空白、Git diff | 必备文档、链接目标或锚点缺失，共享文档依赖 Git 忽略路径，或空白错误 |
| 治理记录 | `check-governance.ps1` 核对包名单、evidence、build-log、ADR 索引、共享链接及显式选中的 Feature | 包名缺失、多余或重复，或记录、引用、任务状态不一致 |
| 仓库结构 | `scripts/check-structure.ps1`，规则在 `scripts/structure-contract.json` | 包未登记、路径/公共导出/`py.typed`/双语 README 缺失、依赖越界、根 manifest 出现 `project` 表、误提交生成物，或 `AGENTS.md` 超过上下文预算 |
| 静态分析 | actionlint 1.7.12（`uvx actionlint-py==1.7.12.25`）、PSScriptAnalyzer 1.25.0 | workflow 语法/表达式错误，或 PowerShell 高信号规则违反 |

根 [`pyproject.toml`](../../pyproject.toml) **只包含 tool 表**，不是 Python project 或 uv
workspace，不得向其加入 project/build-system/dependency-groups。Black 与 isort 不和
Ruff formatter/I 规则混用；CI 不运行自动修复。

Black、isort、Ruff、Pyright、pytest 的版本范围归各包的 dev group 所有，实际版本归各自
uv.lock 所有。这些开发工具不会进入 wheel 的 Requires-Dist。

## 测试分层

测试按契约边界分层，内部协作者使用真实实现，外部边界使用最小协议替身：

- 单元测试覆盖纯函数、值对象、解析和状态机。新增或修改的单元测试不得用
  `unittest.mock` 替换内部协作者；`tmp_path`、环境变量和注入时钟属于隔离手段。
- 集成测试使用真实适配器或本地 loopback/stdio 辅助服务，覆盖持久化、协议、进程、
  取消和清理。辅助服务只绑定本机临时端口，测试结束关闭并清理临时目录。
- E2E 覆盖应用 README 的主要用户流程、安装后入口、配置、持久化、退出码和可观察
  输出。离线脚本与隔离 wheel 安装测试继续作为 E2E 的组成部分。
- 存量测试替身按独立 Feature 迁移；迁移期间不得新增同类用法。

## Prerequisites

- PowerShell 7（`pwsh`）、Git、uv >=0.7.13；CI 固定 uv 0.13.5。
- 可用的 Python >=3.11；CI 显式覆盖 3.11 和 3.14。本机无需全局 `python` 命令。
- 治理检查通过 uv 在隔离环境中使用 Python 标准库 `tomllib` 和 `PyYAML==6.0.3` 解析包配置。
  首次使用需要可用的解释器和解析器缓存，缓存缺失时 uv 会下载。[uv 脚本依赖说明](https://docs.astral.sh/uv/guides/scripts/#declaring-script-dependencies)
- Node 22+：Pyright wrapper 使用已有 Node；入口拒绝缺失或旧版本，不隐式安装 Node。
- 结构检查只依赖 PowerShell 7 和 Git；不需要 uv、Node、包虚拟环境或网络。
- 静态分析：`uvx` 自动使用固定 `actionlint-py==1.7.12.25`；PSScriptAnalyzer 需预先安装：
  `Install-Module PSScriptAnalyzer -RequiredVersion 1.25.0 -Scope CurrentUser -Force`。
- 首次依赖同步、隔离构建及安装需要公开包索引网络，无真实服务、密钥或私有凭据。

## Local entry point

从仓库根目录运行：

```powershell
pwsh -NoProfile -File scripts/quality.ps1
pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-core
pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-common
pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-llm-channel
pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-core -Check format
pwsh -NoProfile -File scripts/quality.ps1 -Check lint
pwsh -NoProfile -File scripts/quality.ps1 -Check type
pwsh -NoProfile -File scripts/quality.ps1 -Check test
pwsh -NoProfile -File scripts/quality.ps1 -Check build
pwsh -NoProfile -File scripts/quality.ps1 -Check docs
pwsh -NoProfile -File scripts/quality.ps1 -Check governance
pwsh -NoProfile -File scripts/quality.ps1 -Check static
pwsh -NoProfile -File scripts/quality.ps1 -Check structure
pwsh -NoProfile -File scripts/test-quality.ps1
pwsh -NoProfile -File scripts/test-governance.ps1
pwsh -NoProfile -File scripts/test-static.ps1
pwsh -NoProfile -File scripts/test-structure.ps1
```

Package 是九个保留 Distribution 名称之一，省略则检查全部。`all` 包含文档、治理、静态分析、
结构检查和包检查；指定 Package 的包级任务不重复执行仓库级检查，`structure` 与
`governance`/`static` 一样保持仓库级。只指定其他 Check 时不宣称其他门禁通过。
工具缺失、锁不一致、安装失败都不会被跳过。

日常开发和 CI 直接运行 `-Check docs`、`-Check governance`。两个入口都检查 Git 已跟踪和
尚未暂存、可提交的项目 Markdown，包括包 README 和持久化 Evidence。默认跳过 Git 忽略的
`specs/`，即使本机 `.specify/feature.json` 仍指向某次历史 Feature。

做 Feature 时，给同一个命令加上本次的目录。例如，在有 `016-deepagents-mcp-config` 的工作区运行

```powershell
pwsh -NoProfile -File scripts/quality.ps1 -Check docs -FeatureDir specs/016-deepagents-mcp-config
pwsh -NoProfile -File scripts/quality.ps1 -Check governance -FeatureDir specs/016-deepagents-mcp-config
```

两条命令在共享文档之外检查该目录下的 Markdown。治理门还核对已有的 Spec 状态、任务编号和
完成标记。选中的目录必须位于 `specs/` 的直接下一级，且包含 Markdown 文件。Spec 可以引用本地
Plan、研究或其他材料。要让别人从共享文档里读到结论，请链接已入库的 ADR、架构说明或 Evidence。

每个包先执行 `uv lock --check` 和 `uv sync --locked`，随后使用该包环境中的工具。
Agent 包同步时显式添加 `--extra mcp`，使格式、类型和测试使用实际 MCP 依赖；
CI 的 Agent 矩阵调用同一入口，不能通过跳过可选依赖代替覆盖。
所有工具显式引用根配置；类型检查显式绑定该包解释器。若要验证指定的已安装 Python，
可设置 `UV_PYTHON`（例如 `3.11`）再运行入口，不会自动回退到其他版本。

脚本输出实际命令及 `exit_code`；终态为 0 或失败 1。它不生成提交或自动宣称阶段完成。
依赖同步会更新忽略的包级环境/元数据/缓存；“只读检查”指不自动重写源码和锁文件。

### Repository structure contract

`scripts/structure-contract.json` 是仓库结构检查的显式契约，记录每个 Distribution 的路径、
允许的内部/外部运行时依赖和可选依赖，以及 `AGENTS.md` 的字节预算。新增、移动或退役包时
同步更新该文件；`-Check structure` 从 Git 已跟踪和未被忽略的文件读取实际 manifest，缺少登记、
路径不符、依赖越界，或缺少公共导出、`py.typed`、双语 README 都会失败。检查只依赖
PowerShell 7 和 Git，不创建包环境或构建产物；失败路径由 `scripts/test-structure.ps1` 在
独立临时 Git fixture 中回归。

### Explicitly fixing formatting

下面是会修改文件的人工命令，不属于 CI 检查：

```powershell
uv run --locked --directory packages/core/spawn-join-core isort --settings-path ../../../pyproject.toml src tests
uv run --locked --directory packages/core/spawn-join-core black --config ../../../pyproject.toml src tests
```

先 isort 再 Black。替换包目录可处理其他 Distribution；`uv --directory` 会改变工具工作目录，
因此工具参数应相对于包目录，或者使用绝对路径。

## Artifact isolation

构建目标及其本仓库上游包时先复制源码到唯一临时 staging，排除环境、缓存和旧构建产物，
再用 `uv build --no-sources` 构建。不会在真实包目录中新建 build/dist 目录。
第三方运行时依赖从目标包的锁导出；本仓库包显式排除，改为安装本次构建的 wheel。
全新 venv 中执行 `uv pip check` 和 `python -I` 导入，避免 editable 安装掩盖包缺失问题。
Personal Agent 的隔离安装还核对 Distribution 名称、console script 的目标及
`py.typed`，并运行该环境生成的命令查看 `--help`。门禁回归覆盖入口缺失和启动失败。

Common 额外验证两种安装：基础 wheel 环境不含 Pydantic 或领域包，并实际执行严格读取；
独立的 `validation` extra 环境从锁导出可选依赖，安装本次 wheel 后实际执行校验结果与
异常转换、原因链检查。包的 dev 环境中有 Pydantic，不能用它代替默认安装隔离验证。

Agent 同样使用两个全新 wheel 环境：基础安装验证没有 FastMCP/MCP 且默认根可导入；
`mcp` 安装从锁导出可选依赖，安装本次构建的本地 wheels，实际导入官方
Client、ClientGroup、MCPConfig、MCPAdapter，并通过公开入口执行混合 stdio/HTTP 调用、可选失败降级、本次 stdio PID 退出与宿主 HTTP 服务继续可用；基础 wheel 也验证缺少 extra 的安装提示。
无密钥混合协议与离线原生图示例：`uv run --locked --extra mcp --directory packages/infra/agent-deepagents python examples/mcp_tools.py`。
示例使用自有 stdio／loopback HTTP 服务和临时配置，不连接生产服务。
配置、失败策略、工具选择和资源清理由包内测试验证；分发消费者验证安装后的公开入口与实际协议调用。

临时目录父路径默认使用系统临时目录；本机可设置 `SPAWN_JOIN_TEMP_DIR` 为已存在路径。
成功或失败都会在 finally 中删除本次创建的唯一子目录，不清理整个父目录或用户源树。
九个保留包均维护包级 README、LICENSE 与 `license` 元数据；构建不再产生
`sdist: standard file not found` 警告。每个保留包（含 `apps` 分组的宿主应用）使用自己的锁文件、
质量 Profile、隔离 wheel 安装和 CI 矩阵。

## CI and merge protection

[`quality.yml`](../../.github/workflows/quality.yml) 对所有 PR、main push 和手动运行启用：

- 九个保留包 × Linux/Python 3.11、Linux/Python 3.14、Windows/Python 3.11，共 27 组合；
- 独立 governance job 执行文档、仓库结构检查、PR 证据检查和门禁故障回归；
- 最后固定名称 `Quality Gate`，只有 packages 和 governance 都为 success 才成功；
- 无路径过滤，避免只改文档时 required check 永远 pending；
- contents:read，governance 另有 pull-requests:read 供 Close 核对；checkout 不持久化凭据、Action 固定 SHA、明确超时、取消过期运行；
- 不使用 pull_request_target，不发布、不部署、不修改 GitHub 设置。

**Merge protection**: 仓库 Ruleset `main` 已启用 PR、线性历史、禁止删除和 force push，
并把 `Quality Gate` 设为 required status check；`strict_required_status_checks_policy=true`，
合并前分支必须与 main 同步。配置已由 API 核对；临时失败 PR #3 的 `mergeStateStatus`
为 `BLOCKED`，验证后已关闭。

### PR 共享证据

在[PR 模板](../../.github/pull_request_template.md)填写两行。第一行填 `Delivery-Evidence`，值为
`.specify/delivery/<run-id>/evidence.md`。第二行填 `Delivery-Stack`，按实际发布方式取值。

| 发布方式 | `Delivery-Stack` 示例 | 合并前的检查 |
| --- | --- | --- |
| 单 PR，含多个内部切片合发 | `single` | PR head 必须新增或更新本次验收文件。 |
| 分层发布 | `stacked` | 从 PR head 读取同一 run 的 `publication-branches.txt`。最后一层及触及 ADR-0022 的中间层都必须发布当前层的证据；其余中间层可待最终记录生成。 |
| 单独回写 Close | `single` | 沿用原 run 的证据文件。若原合并的 Review 关联 ADR-0022，同一 PR 必须同时替换该 ADR 的实现块。 |

独立的 Harness 治理工作可在单 PR 引用 `harness/evidence/<记录名>.md`，其结果应为 `pass`，
并在同一 Git 树的 `harness/build-log.md` 中可查。SD 运行以及触及 `packages/` 的变更使用对应运行的规范路径。
对多层发布，将批准分组中的 PR 源分支按合并顺序抄到 `.specify/delivery/<run-id>/publication-branches.txt`，
每行一个分支。首层带上这个文件，后续层沿用已进入 base 的版本。遇到重新分组，先按 Slice 流程确认并单独发布新的分组依据。
人工评审核对这几行和已批准的分组。完整 Spec 和运行日志继续在本地使用。

CI 用事件中的两个提交和实际源分支读取 Git 对象，用 merge base 排除未更新的旧证据。
要求发布 SD Evidence 的 PR 还比较原生 Evidence 发布摘要的 `reviewed_head` 与 PR head 的完整文件树，只排除这个 run 的 `evidence.md`。
请在发布分支保留 CI 能读取的审查提交。产品文件、配置或分组表有变化时，重新 Review，刷新发布摘要中的审查身份和指纹，将旧快照完整保留在历史区。CI 与原生 Close 都读取摘要中的首个审查身份。
本地治理检查仍能读取 squash 后旧审查提交已不可达的历史档案。正文编辑和推送新提交都会重跑 PR 检查。

本机保留 GitHub 的 `pull_request` 事件 JSON 并取齐其中两端提交后，可从仓库根目录复跑同一检查。

```powershell
pwsh -NoProfile -File scripts/check-pr-evidence.ps1 -EventPath ./pr-event.json
pwsh -NoProfile -File scripts/test-pr-evidence.ps1
```

### ADR-0022 Review

三条交付 Lane 的最终 SD Review 通过 [ADR 范围配置](../../.specify/adr-review.json)识别 [ADR-0022](../decisions/agent/0022-personal-agent-recurring-schedules.md) 的关联改动。请先同步本机的目标分支引用，Review 使用 `origin/HEAD` 或 `origin/main` 计算变更范围。即使只改代码或测试，命中约束范围也要核对。
独立 Reviewer 对照当前 ADR 条款、实现和实际测试断言，核对涉及的固定节拍、漏跑只补最新一次、重叠与重启去重等约束。实现偏离条款或证据缺失时，现有 Review 闸门停止交付。若维护者改变了决策，先按 ADR 生命周期取得批准。

在当前原生 Review 报告中记录 ADR-0022 核对回执，绑定本轮 ticket、内容指纹和目标 SHA。刷新代码、测试或 ADR 后重新核对。核对通过后，Evidence 将回执中的判定和实际审查提交写入本层规范 `evidence.md` 的当前发布摘要。

```text
- **adr_0022_review**: pass
- **adr_0022_reviewed_head**: <本次 ADR 核对的完整提交 SHA>
```

`check-pr-evidence.ps1` 从 merge base 与 PR head 判定是否触及上述范围，并验证 ADR 核对的 SHA 与 `reviewed_head` 相同、审查树与发布树一致。代码或约束变更后重新 Review，再同步摘要。
Personal Agent 的包测试从本次 pytest 的 JUnit 报告确认[调度回归](../../packages/apps/personal-agent/tests/test_schedule.py)已执行并通过，覆盖漏跑合并、重启去重，以及一次性计划等待时不重复派发、成功和失败后停用。删掉或跳过任一必需用例都会使 Quality Gate 失败。

合并后的 [ADR-0022 回填](spec-kit-delivery.md#adr-0022-close-回填)复用同一份 Evidence 和原 ADR 文件。CI 通过 GitHub 只读 API 校验原 PR 的合并 SHA、发布头及目标分支，再读取原合并树中的 Review 关联。回填应仅替换已有标记内的实现块；其他 ADR、源码、测试和原 ADR 的决策正文均在允许范围之外。目标分支已有同一 Run 的 Close 结果时拒绝重复回填。

新增、改名或退役包后，运行 `pwsh -NoProfile -File scripts/quality.ps1 -Check governance`。
它从 Git 已跟踪和未被忽略的新 `packages/*/*/pyproject.toml` 读取实际文件中的 `[project].name`，
逐个核对 GitHub Actions 的 `jobs.packages.strategy.matrix.package`、Spec Kit 包级 Quality Profile 的
`id`、本地 `quality.ps1` 的 `-Package` 可选值和 `$packages` 描述表的键。缺项、多项和重复项
都会报出具体来源和包名。即使两边包的数量相同，填错名称也会使治理门失败，并传递给 `Quality Gate`。

## Regression and limitations

`scripts/test-quality.ps1` 在路径含空格的临时 Git fixture 中运行真实工具：Core 与 Common
各自的全流程成功，以及 Black、isort、Ruff、类型、失败测试、wheel 导入失败、零测试、
坏链接的拒绝场景。Common 还验证基础包意外导入 Pydantic、可选校验导入失败和已安装
helper 未执行操作时，构建门禁都必须失败。
Agent 回归还验证测试入口实际安装 MCP extra、协议失败不能跳过，以及隔离 extra wheel 的官方导入、实际工具调用探针失败会传递为门禁失败。CI 保留既有 OS/Python 矩阵，并在 Linux/Python 3.11 显式断言和验证最低 FastMCP 4.0.11 / LangChain 1.4.8 客户端。
`scripts/test-governance.ps1` 用独立 fixture 覆盖治理场景（合法结构、缺字段、非法
状态词、未索引 ADR、本地-only 链接、未跟踪 Markdown 的坏链接、evidence 未进 build-log、
缺失 build-log、状态矛盾、重复任务 ID、纯文档跟进不告警、非文档变更告警、superseded
evidence 抑制 freshness warning、缺失 superseded_by 目标、不安全 Delivery 配置、单双引号
gate、拒绝无引号 gate、安装器拥有的 Markdown 链接边界、Delivery evidence 字段/截断 SHA、
不安全 artifact policy 和自动 hook，以及英文 README 的证据豁免、链接检查和其他 README
前缀文件仍需证据字段）。仅 `README.md` 与 `README.en.md` 作为 evidence 目录说明页豁免
证据元数据检查；两者仍参与文档链接检查。回归也覆盖本地历史 Spec 隔离、显式选中的
Feature、同页和跨文件锚点、中文标题、重名标题和代码示例。
`scripts/test-static.ps1` 覆盖 3 个静态分析场景（合法结构、坏 workflow、`Invoke-Expression`）。
检查探针内容没有被格式检查重写，也不产生根级环境/锁/构建目录。
`scripts/test-structure.ps1` 在路径含空格的临时 Git fixture 中覆盖 9 个结构场景：合法结构、
缺少英文 README、隐式公共导出、缺少 `py.typed`、内部依赖越界、外部依赖越界、根 Python
project、已跟踪构建产物和 `AGENTS.md` 预算超限；只使用 PowerShell 和 Git。

- pytest 用例覆盖九个保留包的导入、身份、运行时依赖边界，以及 LLM 契约、工厂、同步行为，和
  DeepAgents 装配/委派/诊断契约；具体数量随包演进，不把用例数量当作业务覆盖率。
- 两个门都解析 Markdown 链接，检查本地目标是否存在。目标为 Markdown 文件时还检查同页与跨文件
  的 `#标题` 和显式 HTML 锚点，按 PowerShell 7 自带 Markdig 的 GitHub 模式生成标题 ID。
  外部网址、非 Markdown 文件内的片段、代码围栏和行内代码中的示例不做锚点检查。
- `docs` 对根 `README.md`、`AGENTS.md`、Constitution、`docs/`、`harness/` 及显式选中的
  Feature 检查尾随空白，并执行 `git diff --check`。
- 治理检查验证结构和索引一致性；evidence 的语义是否覆盖改动、freshness 是否仍有效
  仍需人工评审（落后且期间有非文档路径变更时产生 warning；纯文档追加不告警）。
- 历史 evidence 可用 `- superseded_by: <仓库内证据路径>` 指向更新、覆盖同一关注点的记录；
  目标必须存在，否则检查失败。该字段只抑制 freshness warning，不删除旧记录或改写结论。
- 静态分析只覆盖 workflow 语法/表达式和 PowerShell 高信号规则，不验证运行时行为；
  `.agents/skills/` 的第三方脚本不在扫描范围。治理链接检查也不重写或校验安装器管理的
  `.opencode/commands/`、`.specify/extensions/` Vendor Prompt/README 的上游相对链接。
- 结构检查只证明包清单、路径、公共文件存在和声明的依赖方向，不证明 README 内容、包行为
  或依赖的实际安装结果；这些仍由包质量门、文档同步和 Review 负责。
- 本期不安装 pre-commit、coverage 百分比门槛、漏洞扫描或发布流水线。
- Standalone 质量入口/CI 不是 Spec Kit hook；[Release Delivery](spec-kit-delivery.md) 已接入
  项目原生命令和质量 Profile，Hook 关闭，安装不等于 Ralph 执行通过。
- 增加依赖、接口或目录后，必须同步测试、脚本中的本地构建依赖映射、文档和实际证据。

活动 Feature 以本机 `.specify/feature.json` 为准；`specs/` 为 Git 忽略，不保证存在于
干净检出。可共享的实施与验证记录见
[Harness evidence](../../harness/evidence/phase-01-python-quality-gates.md)。
