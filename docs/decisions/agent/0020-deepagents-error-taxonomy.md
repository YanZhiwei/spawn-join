# ADR-0020: DeepAgents 配置错误与运行期委派错误的公共分类

- Status: Proposed
- Date: 2026-12-02
- Domain: agent
- Classification: 本决策约束 `spawn-join-agent-deepagents` 的公共错误基类、宿主捕获语义和兼容迁移，属于 agent 领域。
- Decision owner: 仓库维护者
- Accepted by / date: 未批准
- Depends on: [ADR-0010](0010-deepagents-product-boundary.md)
- Related: [ADR-0014](0014-deepagents-p1-capabilities.md)、[ADR-0017](0017-mcp-product-integration.md)；本实现的 Feature 规格和计划保存在本地忽略的 `specs/020-agent-deepagents-p2/`，不作为长期依赖。
- Supersedes: 无
- Superseded by: 无

## Context and drivers

`spawn-join-agent-deepagents` 当前的 `AgentConfigurationError` 文档和 README 都把它定义为“装配期配置错误基类”，但 `DelegationQueueFullError` 与 `DelegationTimeoutError` 是图运行后由 `DelegationController` 产生的运行期状态，仍然继承该基类。宿主如果按配置错误捕获，会把队列满或 deadline 误判为装配失败，影响重试、告警和用户提示。

包当前版本为 `0.0.1.dev0`，ADR-0010 记录没有既有发布消费者。P1 已完成装配计划、报告和测试夹具整理；本决策只处理错误分类和 MCP 内部边界，不改变装配结构或 MCP 资源所有权。

约束：
- 错误消息继续脱敏，原始上游异常保留在 `__cause__`；
- `CancelledError`、`GraphInterrupt` 和 Provider 错误语义不被错误层级改写；
- 不新增 Distribution、依赖或公共 MCP 类型；
- MCP 的上下文生命周期、关闭顺序和异常原因链不变。

## Options considered

1. **干净拆分（采用）**：新增 `AgentError` 根和 `AgentRuntimeError`；队列满/超时迁入运行期分支。语义清晰，代价是 0.1.0 前的一次公共捕获语义变化。
2. **过渡双继承**：运行期错误同时继承 `AgentRuntimeError` 和 `AgentConfigurationError`。兼容旧捕获，但“运行期错误也是配置错误”的矛盾仍在，且会长期保留两个含义。
3. **保持现状**：不解决 P2 的核心问题；拒绝。
4. **把 `LLMCallError` 也并入 `AgentError`**：会扩大公共契约并影响 `ContextOverflowError` 的多重继承捕获面；本次拒绝。

## Decision

采用选项 1，并确定以下长期契约：

```text
AgentError(Exception)
├── AgentConfigurationError(AgentError)
│   ├── ModelBindingError
│   ├── SubagentConfigurationError
│   ├── MiddlewareConfigurationError
│   ├── UnsupportedSyncDelegationError
│   ├── RecoveryConfigurationError
│   ├── ContextConfigurationError
│   ├── ProfileConfigurationError
│   └── RubricConfigurationError
└── AgentRuntimeError(AgentError)
    ├── DelegationQueueFullError
    └── DelegationTimeoutError

LLMCallError(Exception)                 # 独立错误树
└── ContextOverflowLLMError(LLMCallError, ContextOverflowError)
```

- `AgentConfigurationError` 只表示装配期/用法输入错误。
- `AgentRuntimeError` 表示图运行后的运行期委派错误；队列满和超时不再可被 `AgentConfigurationError` 捕获。
- `UnsupportedSyncDelegationError` 保留在配置/用法分支，因为它源于宿主执行方式不兼容，而不是运行期资源状态。
- `LLMCallError`/`ContextOverflowLLMError` 不并入 `AgentError`。
- 本次不保留双继承过渡；README 与测试明确迁移。
- MCP 公共错误类保持现有继承和资源契约；本决策不擅自将它们迁入新运行期分支。

## Key design and invariants

- 公共导出由 `spawn_join_agent_deepagents.__init__.__all__` 显式列出新增类型。
- 所有错误消息仍是安全文本；分类变化不改变消息、`__cause__` 或取消/中断传播。
- MCP 内部共享记录改为包内非公共 `Configuration`，不是公共类型；MCP `assert` 只改为内部不变量校验，不改变异常原因链。
- MCP 的 `ExceptionGroup` 重构不属于本决策范围。

## Consequences and migration

收益：
- 宿主可以用两个独立分支处理装配失败和运行期委派失败；
- 公共错误文档与实现一致；
- 预发布阶段完成一次清晰迁移，避免 0.1.0 后破坏兼容。

成本与迁移：
- 旧代码 `except AgentConfigurationError` 不再捕获队列满/超时；需要增加 `except AgentRuntimeError`。
- 无持久化或数据迁移；只影响异常捕获和公共导出。
- 如果未来出现已发布消费者且需要兼容，应通过新 ADR 评估别名或双继承退场策略，而不是修改本决策的历史记录。

重新评估触发条件：
- 0.1.0 发布后出现真实消费者依赖旧捕获；
- MCP 公共错误也需要分类；
- DeepAgents/LangChain 错误契约变化。

## Verification and implementation status

实现位于 `packages/infra/agent-deepagents`；Feature 规格和计划保存在本地忽略的
`specs/020-agent-deepagents-p2/`，不作为长期依赖。

截至 2026-12-03 的实际验证：
- `tests/test_public_api.py` 与 `tests/test_execution.py`：27 passed，覆盖 `AgentError`/
  `AgentRuntimeError` 导出、配置/运行期分类、`LLMCallError` 独立性和迁移文档。
- MCP 配置/选择/生命周期/加载测试：87 passed；`test_mcp_loading.py` 的内部不变量在正常和
  `python -O` 下均通过。
- MCP 源码文档统一为英文，静态检查确认不存在 `reportPrivateUsage` 抑制。
- `pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-agent-deepagents`：exit 0；
  `uv lock --check`、`uv sync --locked --extra mcp`、Black、isort、Ruff、Pyright strict、
  pytest（321 passed）、wheel/sdist、隔离安装、`pip check` 和 MCP extra probe 全部通过。

当前状态仍为 Proposed；实现和审查完成后由维护者决定是否 Accepted。

## Revision history

- 2026-12-02：提出配置错误/运行期委派错误分离的候选决策；状态 Proposed。
