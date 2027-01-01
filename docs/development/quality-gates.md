<!-- sd-governance: quality-gates@6 -->
# SpawnJoin 质量门

本文件只保留实际检查入口、前提和已知限制。机械规则、阈值与路径匹配由原生工具配置和
`.specify/extensions/quality/quality-config.yml` 拥有；这里不复制规则或数字。

<!-- sd-section: local-checks -->
## 1. 路径匹配与检查入口

- Quality 配置：`.specify/extensions/quality/quality-config.yml`（Profile／路径／命令摘要：未采纳，`profiles: []`、`standards: []`、`policy_sources` 为空，`unprofiled_changed_paths: block`、`reuse_passing_hooks: true`；当前均走原生入口）
- 原生规则配置：`packages/**/pyproject.toml`、`packages/**/uv.lock`、`.github/workflows/*.yml`、`.github/pull_request_template.md`

从仓库根执行，`<path>` 为 [CI 矩阵](../../.github/workflows/ci.yml) 中的包路径。使用 Python 3.11+、Git 和 uv，每包有独立环境和锁文件。

| 路径或范围 | Profile | 原生配置 | 检查命令 | 前提或限制 |
| --- | --- | --- | --- | --- |
| 受影响包 | 未采纳 | `packages/**/pyproject.toml`、`packages/**/uv.lock`、[CI 矩阵](../../.github/workflows/ci.yml) | `uv sync --locked --directory <path>`，再运行 `uv run --locked --no-sync --directory <path> pytest -q` | 选取受影响包及下游；`agent-deepagents` 同步时加 `--extra mcp` |
| LangChain Provider 单元覆盖率 | 未采纳 | [包 README 的 coverage 命令](../../packages/infra/llm-provider-langchain/README.md#开发与验证)、`packages/infra/llm-provider-langchain/pyproject.toml` 的 `[tool.coverage.*]` | `uv run --locked --no-sync coverage run -m pytest -q --ignore=tests/integration --ignore=tests/live --ignore=tests/test_live_entrypoints.py`，再运行 `uv run --locked --no-sync coverage report`（在包目录执行） | 仅适配器源码，含语句和分支，排除集成、live 和运行入口检查；阈值以包 manifest 为准；包 CI 必过步骤 |
| Personal Agent MCP | 未采纳 | `packages/apps/personal-agent/pyproject.toml`、[CI](../../.github/workflows/ci.yml) | 默认套件完成后，`uv sync --locked --extra mcp --directory packages/apps/personal-agent`，再运行 `uv run --locked --no-sync --directory packages/apps/personal-agent python -c "import fastmcp, mcp, langchain.mcp"` 和 `uv run --locked --no-sync --directory packages/apps/personal-agent pytest -q tests/test_mcp_host.py` | 本地 MCP 夹具可启动；默认环境与 MCP 环境分别验证；CI 先确认三个模块可导入 |
| 锁文件 | 未采纳 | `packages/**/uv.lock`、`packages/**/pyproject.toml`、[发布流程](../../.github/workflows/publish-package.yml) | `uv lock --check --directory <path>` | 包路径和锁文件均存在；发布流程逐包执行 |
| LLM Provider live | 未采纳 | `packages/infra/llm-provider-langchain/pyproject.toml`、[包 README 的单用例/整套命令](../../packages/infra/llm-provider-langchain/README.md#真实-key-live-测试)、[手动 live 工作流](../../.github/workflows/llm-provider-live.yml)、`.zed/tasks.json`、`.zed/debug.json` | `uv run --locked --no-sync pytest -q --run-live --live-model-file PATH <test-node>`；工作流在包目录执行文本与流式各一条 | 显式 `--run-live --live-model-file PATH`、选中条目 Key、模型权限与调用预算；默认跳过；collect-only 不调用；启用后缺配置/Key、外部错误或无实际 live 成功结果非零；工作流限默认分支和 `llm-live` environment |
| 治理文档 | 未采纳 | `.specify/extensions/delivery/templates/project-docs/`、`.specify/extensions/delivery/scripts/governance_template.py`、`.github/pull_request_template.md` | `python3 .specify/extensions/delivery/scripts/governance_template.py check <template-id> <path> --require-managed`，配合 `git diff --check` 与链接核对 | 使用 `list` 获取模板和路径；Git 仓库移植检查见 [Harness](harness.md)；检查标记、章节和表格结构，语义及双语一致性由评审核对 |

没有可执行入口的检查写为未配置、未执行或 blocked。项目未采用 Quality Profile 与 Docs Sync 投影，按上述原生脚本、manifest 或 CI 入口记录路径、命令与限制。安装器拥有的 `.specify/extensions/`、宿主命令目录和构建缓存不进入项目源码检查范围，除非任务本身在验证这些安装资源。

<!-- sd-section: ci-and-limitations -->
## 2. CI、Hook 与已知限制

- CI 工作流、触发条件与平台：[CI](../../.github/workflows/ci.yml) 在 PR、推送 `main` 或 `workflow_dispatch` 时运行；九包矩阵在 Ubuntu、Python 3.11、uv 0.13.5 上按锁文件同步，`Quality Gate` 要求整个测试矩阵成功；[发布流程](../../.github/workflows/publish-package.yml) 为手动 `workflow_dispatch`，按包构建并验证候选 wheel/sdist 后上传 Release 产物并更新 PEP 503 索引；[LLM Provider Live](../../.github/workflows/llm-provider-live.yml) 为手动、仅默认分支、`llm-live` environment。`main` 的[生效 GitHub Ruleset](https://api.github.com/repos/YanZhiwei/spawn-join/rules/branches/main)要求 PR、线性历史和最新基线上的 `Quality Gate`；远端最低审批数为 0，未要求解决所有评审线程，评审义务仍由 Constitution 定义。
- 本地 hooks 与 CI 覆盖：当前钩子目录只有 `*.sample`，`core.hooksPath` 未配置，pre-commit/pre-push 未启用；本地检查由项目命令与 CI 承担。CI 覆盖测试矩阵、LangChain Provider 单元覆盖率、Personal Agent MCP、发布验证与手动 live 工作流；其他静态检查未纳入 CI。
- 当前未执行或阻塞的检查及原因：`Quality Profile` 与 `Docs Sync 投影` 当前未采纳；Ruff、Black、isort、Pyright 仅有包 dev 依赖声明，未纳入 CI；其他包未启用覆盖率门禁；Windows 目录链接和事件循环差异需独立记录；真实 Provider live、远端 environment 配置及 GitHub Ruleset 当前状态须分别实测/读取，不能由本地配置或绿色 CI 推断。

| 验证层 | 入口 | 环境与证据 | 已知限制 | 影响 |
| --- | --- | --- | --- | --- |
| PR 测试 | CI 的 `pytest` 与 `quality-gate` | Ubuntu 套件与 PR 对应结果；本地在实际平台执行同类命令。 | Windows 目录链接和事件循环差异需要单独记录。 | 合并须遵守 `main` Ruleset。 |
| 发布产物 | 手动发布时构建 wheel/sdist，再从候选 wheel 安装并检查依赖、包导入和两个已安装 CLI。 | 在用锁文件配置运行依赖的独立环境验证，之后上传 Release 产物与更新 PEP 503 索引。 | 验证范围为发布候选和锁定依赖。历史版本升级、真实 Provider 和远端索引可用性分别验收。 | 验证失败停止本次发布。 |
| 手动 Provider live | [LLM Provider Live](../../.github/workflows/llm-provider-live.yml) | 维护者配置 `llm-live` environment（仅默认分支）及对应 Key 后手动选择一个协议/模型，执行文本与流式两条检查。 | 本地工作流/配置生成检查不证明远端 environment 已配置或服务已调用；token 预算不等于金额额度。 | 独立于日常 required Quality Gate；保留该次真实运行、失败与跳过证据。 |
| 扩展与静态检查 | [Harness](harness.md)、包 dev 依赖 | 当前使用原生 pytest、LangChain Provider 单元覆盖率、评审和 SD 辅助检查。 | 其他包未启用覆盖率门禁；Ruff、Black、isort、Pyright 和文档检查未纳入 CI。 | 项目规则由各自拥有者评审。 |

## 3. 规则拥有者

| 规则 | 执行或审查拥有者 | 权威来源 |
| --- | --- | --- |
| 测试与运行时依赖 | pytest、uv 和 GitHub Actions | 包 manifest、锁文件、[测试策略](testing-policy.md) 和 [CI](../../.github/workflows/ci.yml) |
| 公开 API、架构、例外 | 包测试和适用评审 | 包 README、[架构边界](../architecture/boundaries.md)、[ADR](../decisions/README.md)、[技术债与例外](technical-debt.md) |
| 交付证据和独立审查 | PR、CI 与审查人 | [Constitution](../../.specify/memory/constitution.md)、[PR 模板](../../.github/pull_request_template.md) |
| 安装产物与发布 | GitHub Actions | [发布流程](../../.github/workflows/publish-package.yml) |

## 4. SDD 与交付门禁

验收义务按 [Agent 交付入口](../../AGENTS.md#02-规划执行与证据) 落入原生工件。PR 记录实际检查、退出结果、覆盖范围和剩余限制。Feature 和高风险 Bugfix 的独立审查遵守 Constitution。扩展版本、宿主和原生 hooks 见 [Harness](harness.md)。Quality Profile 与 Docs Sync 投影当前未采纳。

## 5. 门禁覆盖与采纳状态

| 规则与权威来源 | 影响路径 | 原生检查或语义拥有者 | 义务 | 实际状态与证据 |
| --- | --- | --- | --- | --- |
| 包测试与汇总 | `packages/`、PR | [.github/workflows/ci.yml](../../.github/workflows/ci.yml)、[生效规则](https://api.github.com/repos/YanZhiwei/spawn-join/rules/branches/main) | required | configured: GitHub 要求 `Quality Gate`，提交结果见该 PR 的检查列表。 |
| 发布分发物 | 包 manifest、锁文件、wheel/sdist | [.github/workflows/publish-package.yml](../../.github/workflows/publish-package.yml) | required | configured: 手动发布时在上传之前校验锁文件和候选 wheel。 |
| 交付审查和证据 | Feature、高风险 Bugfix、PR | [Constitution](../../.specify/memory/constitution.md)、[PR 模板](../../.github/pull_request_template.md) | required | configured: 人工审查并记录适用证据，GitHub 当前未设固定审批人数。 |
| 治理、宿主与架构 | 适用文档、宿主、跨包契约 | SD 模板与 Git 策略助手、包契约测试及人工评审 | advisory | configured: 模板和 Git 检查可本地执行，架构约束的语义由评审核对。 |
| 静态分析和依赖边界自动化 | `packages/` | 现有 dev 工具声明，尚无仓库级检查或基线 | proposed | not-configured: dev 依赖存在，CI 暂未调用统一工具或依赖检查器。 |
| 实时 Provider | `packages/infra/llm-channel/tests/test_live.py`、`packages/infra/llm-provider-langchain/tests/live/` 与手动 live workflow | pytest 显式开关、选中模型配置与环境秘密 | advisory | configured: 按 [测试策略](testing-policy.md) 授权运行，默认离线跳过；environment 配置及真实远端结果须单独验证。 |
| 密钥检查与推送保护 | GitHub 仓库 | GitHub Secret Scanning 与 Push Protection | advisory | configured: 仓库启用两项设置，证据来自 GitHub 设置，产品 CI 不执行统一依赖漏洞扫描。 |

表格记录持续适用的义务。执行次数、跳过、失败、修复和剩余风险由对应候选的 PR、CI 或发布记录保存。
