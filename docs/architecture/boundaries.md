<!-- sd-governance: architecture-boundaries@1 -->
# SpawnJoin 架构边界与约束

[仓库地图](repository-map.md) 提供包名和入口。依赖声明以各包的 `pyproject.toml` 为准，长期设计取舍由 [ADR](../decisions/README.md) 维护。

<!-- sd-section: ownership-and-dependencies -->
## 1. 模块职责、接口与依赖

- 各 Distribution 独立声明、锁定、测试和构建。跨包调用走已声明的依赖和公开接口，并保留现有调用者契约。
- `core` 提供框架无关的基础能力与 LLM 契约。Provider SDK 接入在 `llm-channel`，LangChain 与 DeepAgents 类型可由各自适配层公开。应用可通过其公开接缝组合运行时。
- `llm-model-sync` 按需生成快照，运行依赖 Core 契约，LangChain 适配器只用于开发测试。`agent-work` 独立于模型和 Agent 框架，`personal-agent` 在应用层组装模型、Agent 装配及持久任务能力。

<!-- sd-section: data-and-effects -->
## 2. 数据、外部系统与故障边界

- `agent-work` 拥有独立 WorkStore、SQLite 写入、租约与 fencing。`personal-agent` 拥有应用的数据根、工作项、审批、调度、线程 checkpoint 和工作区文件。涉及持久数据的改动需验证旧数据兼容性、迁移或恢复路径。
- `llm-model-sync` 拥有派生快照和缓存。显式同步命令才访问元数据源，应用通过配置读取已存在的快照，用户的 `model.yaml` 保持独立。
- Provider 凭据通过环境变量或受验证的注入入口处理。Personal Agent 负责权限、工作区限制和外部工具审批，模型输出不能充当授权。MCP、SDK 会话和后台任务由对应入口管理关闭、取消、超时与重试后的状态。

<!-- sd-section: binding-rules -->
## 3. 约束与验证

| 规则 | 适用约束 | 权威来源 | 验证 |
| --- | --- | --- | --- |
| `core-no-langchain` | `packages/core/`、`llm-channel` 与 `agent-work` 的运行依赖保持框架无关。 | 各包 manifest 和公开 API | 包契约测试覆盖部分依赖，评审核对变更涉及的声明与导入。 |
| `declared-public-dependencies` | 消费包通过公开 API 使用已声明的依赖。 | `pyproject.toml`、包 README 与导出 | 对照调用者、锁文件和受影响包测试。 |
| `personal-agent-effects` | 应用拥有权限、工作区和持久状态，执行器遵守其审批与恢复契约。 | [Personal Agent](../../packages/apps/personal-agent/README.md) | 离线 CLI、工作区隔离、SQLite 与 MCP 宿主测试。 |

Feature 的 Plan 引用适用规则及验证入口。跨包导入与循环目前由人工评审核对。

<!-- sd-section: evolution-and-exceptions -->
## 4. 演进与例外

改变上述边界前，明确受影响方、替换方案、数据迁移及验证证据。形成或替代长期决定时走 [ADR 生命周期](../decisions/README.md)，例外按 [Constitution](../../.specify/memory/constitution.md#rule-owners-and-exceptions) 审批。
