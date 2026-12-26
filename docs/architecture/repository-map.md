<!-- sd-governance: repository-map@1 -->
# SpawnJoin 仓库地图

本页说明当前实现的位置、职责和阅读入口。依赖与数据约束见 [架构边界](boundaries.md)。每个源目录的 `pyproject.toml`、`uv.lock` 和包公开导出定义实际契约。

<!-- sd-section: structure-and-ownership -->
## 1. 当前结构与职责

| 路径 | 职责 | 边界或不负责 | 主要入口 |
| --- | --- | --- | --- |
| [core/spawn-join-core](../../packages/core/spawn-join-core/README.md) | 共享契约和基础结构 | 目前是骨架 | `spawn_join_core.__version__` |
| [core/common](../../packages/core/common/README.md) | 跨领域输入读取与校验 | 校验依赖通过可选 `validation` extra 提供 | `FieldReader`、`validation.validate_with` |
| [core/llm-provider](../../packages/core/llm-provider/README.md) | LLM 协议、端点、通道契约、元数据与错误 | Provider 连接由适配包提供 | `EndpointConfig`、`Channel`、`ProtocolKind` |
| [infra/llm-channel](../../packages/infra/llm-channel/README.md) | Provider 连接检查、认证与模型发现 | 请求路由由调用方决定 | `create_channel` |
| [infra/llm-provider-langchain](../../packages/infra/llm-provider-langchain/README.md) | LangChain 模型构造、命名目录与模型文件 | 元数据同步由独立工具触发 | `create_chat_model`、`load_model_catalog` |
| [infra/llm-model-sync](../../packages/infra/llm-model-sync/README.md) | 显式获取、校验和同步模型元数据 | 应用运行时负责选择是否读取快照 | `spawn-join-model-sync`、`SourceRegistry` |
| [infra/agent-deepagents](../../packages/infra/agent-deepagents/README.md) | 原生 Supervisor 装配、受控委派及 MCP 接缝 | 宿主管理业务权限和持久化 | `build_supervisor`、`ModelBindings` |
| [infra/agent-work](../../packages/infra/agent-work/README.md) | 可持久化任务、租约、重试、SQLite 与 ZeroMQ | 执行器和具体业务由调用方注入 | `WorkRunner`、`SqliteWorkStore` |
| [apps/personal-agent](../../packages/apps/personal-agent/README.md) | 本地 Agent 应用，负责编排、审批、调度、记忆与 CLI | 工作区内的数据与工具操作受宿主控制 | `spawn-join-personal-agent`、`open_host_session` |
| [scripts/build_pypi_index.py](../../scripts/build_pypi_index.py) | 从 Release 元数据生成 PEP 503 索引 | 发布由 GitHub Actions 执行 | [发布流程](../../.github/workflows/publish-package.yml) |

<!-- sd-section: dependencies-and-boundaries -->
## 2. 依赖方向、数据与外部边界

跨包依赖和数据所有权见 [架构边界](boundaries.md)。测试位于每个包的 `tests/`，用于覆盖公开导出、数据和运行时行为。测试范围由 [测试策略](../development/testing-policy.md) 定义。

<!-- sd-section: reading-paths -->
## 3. 角色化阅读路径

| 任务 | 先读 | 再看 | 核对 |
| --- | --- | --- | --- |
| 选择包或调用 API | 根 README、上表 | 包 README 和 `src/` 的公开导出 | 最短示例与错误语义 |
| 修改架构或数据 | [边界](boundaries.md)、[适用 ADR](../decisions/README.md) | 调用者、manifest、持久化入口 | 兼容性、迁移、恢复与回归 |
| 实现、测试或发布 | [质量门](../development/quality-gates.md) | [测试策略](../development/testing-policy.md)、[验证配方](../development/verification-map.md) | 实际命令、影响包和 PR／发布证据 |

<!-- sd-section: gaps-and-plans -->
## 4. 当前缺口与规划

`spawn-join-core` 仍是骨架，九包中没有数据库 Distribution。准备引入新的包或运行时能力时，先按 [架构边界](boundaries.md#4-演进与例外) 判断兼容性及是否需要 ADR。
