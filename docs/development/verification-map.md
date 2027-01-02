<!-- sd-governance: verification-map@3 -->
# SpawnJoin 可重现验证地图

本页维护产品用户路径配方，测试分层见 [测试策略](testing-policy.md)，编码工具验证见 [Harness](harness.md)。

<!-- sd-section: scope-and-boundaries -->
## 1. 范围与边界

| 项目 | 条件 |
| --- | --- |
| 用户入口 | Personal Agent、模型元数据 CLI、DeepAgents Python 装配接口 |
| 运行前提 | Python 3.11+、uv、仓库根及对应锁文件环境 |
| 隔离与清理 | 状态由示例放入自有临时目录，MCP 测试使用配套夹具。禁止共用写入中的测试环境与数据目录。 |
| 证据 | 在对应 PR 或 CI 记录命令、平台、退出码、观察到的行为及未覆盖项。 |

<!-- sd-section: driving-conventions -->
## 2. 驱动约定

先按 [质量门](quality-gates.md#1-路径匹配与检查入口) 同步指定包，再运行匹配场景。核对输出、用户动作和副作用。发生写入时用报告或另一个只读入口检查状态。保留证据后清理本场景创建的资源。

<!-- sd-section: scenario-index -->
## 3. 场景索引

| ID | 用户入口 | 前置条件 | 驱动方式 | 观察重点 | 证据 | 运行条件 |
| --- | --- | --- | --- | --- | --- | --- |
| V-001 | Personal Agent 目标流程 | 应用包 | [离线审批配方](#v-001-personal-agent-离线审批) | 写入等待批准，报告完成 | 输出与退出码 | 离线 |
| V-002 | 模型元数据 CLI | 模型同步包 | [列出元数据源](#v-002-元数据源-cli) | 内置来源与 JSON 契约 | stdout 与退出码 | 离线 |
| V-003 | DeepAgents 装配 | DeepAgents 包 | [Supervisor 示例](#v-003-deepagents-supervisor) | 进程内装配和委派 | 装配报告与答复 | 离线 |
| V-004 | Personal Agent 聊天 | 应用包 | [记忆与恢复](#v-004-personal-agent-记忆与恢复) | 历史保留和回滚 | 示例断言与退出码 | 离线 |
| V-005 | Personal Agent MCP | 应用包 `[mcp]` | [宿主集成测试](#v-005-personal-agent-mcp) | 外部工具发现与批准、可选失败隔离 | pytest 用例结果 | 本地 MCP 夹具 |

<!-- sd-section: scenario-recipes -->
## 4. 场景配方

### V-001 Personal Agent 离线审批

```sh
uv run --locked --no-sync --directory packages/apps/personal-agent python examples/offline_run.py
```

脚本注入 fake model 并通过应用的 CLI `main` 录入、执行和审批。输出依次出现 `waiting_approval`、`approved`、`completed`，报告中出现 `notes.txt exists: True`，退出码 0。写入只落入脚本自有临时目录，进程退出时清理。否决和越界的回归见 `tests/test_e2e_offline.py`。此场景验证 CLI 行为，已安装命令的启动由发布工作流验证。

### V-002 元数据源 CLI

```sh
uv run --locked --no-sync --directory packages/infra/llm-model-sync spawn-join-model-sync sources --json
```

退出 0，输出是 JSON 数组，包含 `id: models.dev`、`license: MIT` 和 `requires_auth: false` 的来源。CLI 只读取内置注册表，不创建快照，无状态需清理。同步写入与失败回退由假源 runner 测试验证。真实远程同步需要另行授权。

### V-003 DeepAgents Supervisor

```sh
uv run --locked --no-sync --directory packages/infra/agent-deepagents python examples/basic_supervisor.py
```

退出 0，核对装配 `Report:`、worker 的 `research result` 和 `The supervisor's final answer.`。示例使用进程内 fake model 状态，无外部连接或文件需清理。持久化和取消行为见装配包测试。

### V-004 Personal Agent 记忆与恢复

```sh
uv run --locked --no-sync --directory packages/apps/personal-agent python examples/offline_mvp.py
```

退出 0，脚本断言审批、记忆回滚和会话重启。核对 `memory_read body verified`、回滚后的新版本和 `restart thread=demo: history preserved`。数据库和工作区位于自有临时目录，退出时清理。

### V-005 Personal Agent MCP

按 [质量门的 MCP 命令](quality-gates.md#1-路径匹配与检查入口) 同步 `[mcp]` 后运行宿主测试。核对本地 fixture 的工具发现、显式审批、degraded 和 required 失败路径均实际执行，且没有因缺少 MCP 依赖被跳过。测试只使用配套夹具和临时资源，由 pytest 和宿主负责结束会话。

<!-- sd-section: maintenance -->
## 5. 维护

入口、稳定输出、数据或权限变化时更新受影响配方和测试链接，再重跑相应场景。各次执行的状态记录在 PR 或 CI。
