# ADR-0023: Personal Agent MCP 宿主接线与默认审批策略

- Status: Proposed
- Date: 2026-12-06
- Domain: agent
- Classification: 约束 Personal Agent 如何组合既有 MCP helper、持有连接生命周期并默认审批外部工具，属于 agent 产品组合层的安全/组合决策。
- Decision owner: 仓库维护者
- Accepted by / date: 未批准
- Depends on: [ADR-0010](0010-deepagents-product-boundary.md)、[ADR-0015](0015-personal-assistant-host-boundary.md)、[ADR-0017](0017-mcp-product-integration.md)
- Related: [ADR-0019](0019-personal-agent-identity.md)、[ADR-0021](0021-personal-agent-memory-maintenance.md)
- Supersedes: 无（补 ADR-0017 的 app 侧接线与审批策略）
- Superseded by: 无

## Context and drivers

ADR-0017 已实现 `spawn-join-agent-deepagents.mcp` 的可选 helper：严格 `mcp.json`、
stdio/Streamable HTTP、必需/可选失败、命名工具集、宿主显式持有 async context；同时明确
“不自动接入或修改该应用”。Personal Agent 现在需要把 MCP 接入基本版本，以便用户通过本地
配置使用外部工具（邮件、日历、检索等），同时保持工作区/审批/凭据边界。

约束：

- MCP 是可选能力；未配置/未安装 extra 时，基础对话/记忆必须可用；
- 宿主持有 MCP session；`agent-deepagents` 不接管 app 的业务资源；
- 外部工具可能产生真实副作用，默认必须人工批准；
- 不实现 MCP Server、OAuth、热更新、网关或工具沙箱；
- 不在日志/报告/错误中泄露 headers/env/凭据；
- 不改变 `agent-deepagents` 公共 API。

## Options considered

1. **宿主显式接线 + 默认全部审批（采用）**：`HostSession` 用 `AsyncExitStack` 持有
   `open_mcp_tools`；取 `tools_for("supervisor")`；默认 gated，按工具名显式放宽。
2. **自动放行所有 MCP 工具**：外部副作用风险过高；拒绝。
3. **按只读/写操作自动分类**：MCP 工具没有统一只读元数据；分类不可靠；拒绝。
4. **app 内实现 MCP Server/Gateway**：超出 ADR-0017/基本版本；拒绝。
5. **把 MCP 依赖变成强制安装**：基础对话/记忆不应依赖 MCP SDK；拒绝。

## Decision

采用选项 1，并确定以下长期契约：

### 配置与生命周期

- 默认配置路径：`<root>/mcp.json`；文件不存在 → MCP 关闭。
- `HostSession` 持有 `AsyncExitStack`；`open_host_session` 在配置存在时：
  1. `open_mcp_tools(path)`；
  2. `McpTools.tools_for("supervisor")`；
  3. 把工具传给 `SupervisorSpec.tools`；
  4. 把 `McpLoadReport` 暴露给 CLI/report；
  5. `aclose` 关闭 connection 与 stack（逆序、幂等）。
- 工具只能在 context 内调用；退出后不提供自动撤销。
- 未安装 `mcp` extra 且配置存在：稳定错误，提示安装 `spawn-join-personal-agent[mcp]`
  或 `spawn-join-agent-deepagents[mcp]`。
- 可选服务失败保留健康工具（degraded）；必需服务失败整体失败并清理。

### 审批策略

- 默认 gated：所有 MCP 工具 + `write_file` + `edit_file` + `delete`。
- `memory_write` 不 gated；它只写 `<workspace>/memory/`，由 `MemoryStore` 校验。
- `--auto-approve-tool NAME` 可按工具名放宽；可重复；启动时输出实际放宽列表以便审计。
- 未批准调用暂停并写入 `ApprovalBook`；批准执行，拒绝不执行。
- 工具可见性不等于权限；命名工具集不改变审批策略。

### CLI 与报告

- `mcp list` 输出安全的 `McpLoadReport`：服务、required、status、tool_count、
  error_stage/error_code；不输出 headers/env/command 参数。
- 未配置：`mcp: not configured`，退出码 0。
- 无效/必需失败：退出码 1；可选失败：degraded，退出码 0。

## Key design and invariants

- 宿主持有 MCP 资源；`agent-deepagents` 只提供 helper，不接管 app 生命周期。
- 默认全部 MCP 工具需要审批；放宽必须显式、可审计。
- 错误/report 脱敏；原始异常保留 `__cause__` 供受控诊断。
- 工作区文件副作用仍受 `FilesystemBackend` + 权限守卫；MCP 外部副作用由审批门禁。
- 不把 MCP 工具输出当系统指令；记忆/计划写入仍走各自校验。
- 无配置/无 extra 时基础能力不受影响。

## Consequences and migration

收益：

- 用户可按需接入外部工具，不必等待 app 内置每个集成；
- 复用 ADR-0017 的严格配置、可选失败和清理语义；
- 默认审批降低外部副作用风险；
- app 与装配包边界清晰。

成本与限制：

- 需要维护 `[mcp]` extra 的安装/测试探针；
- MCP 工具质量/权限由外部服务决定，app 只做审批与路径边界；
- 不做 OAuth/热更新/持续健康/重连/网关；
- 默认审批会增加交互次数，用户可按工具放宽。

迁移：

- 无配置用户无行为变化；首次添加 `mcp.json` 才启用。
- 旧代码不读取 MCP；回滚不影响基础能力。
- 不改变 `agent-deepagents` 公共 API；不新增 Distribution。

## Verification and implementation status

本 ADR 为 **Proposed**，尚未实现。计划验证：

- `test_mcp_host.py`：无配置/有配置、extra 缺失、工具集、默认 gated、auto-approve、
  可选/必需失败、清理、脱敏；
- fixture MCP server：stdio 工具调用、批准/拒绝、degraded；
- `quality.ps1` 的 `[mcp]` extra 安装/导入探针；
- 端到端：chat 中调用 MCP 工具并审批。

实现与证据将在本 Feature 的后续阶段补充；本 ADR 不把计划写成已验证结果。

## Revision history

- 2026-12-06：根据 ADR-0017 和基本版本 MCP 需求，提出宿主接线、默认全部审批、
  `mcp list` 和脱敏报告；状态 Proposed。
