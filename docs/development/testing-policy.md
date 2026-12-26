<!-- sd-governance: testing-policy@1 -->
# SpawnJoin 测试策略

本页负责分层、测试选择、隔离和回归验收。行为验证原则见 [Constitution](../../.specify/memory/constitution.md#iv-testable-contracts-and-precise-types)，实际命令、CI 和发布验收见 [质量门](quality-gates.md)。

<!-- sd-section: test-boundaries -->
## 1. 当前测试边界

| 层级 | 入口 | 验证契约 | 限制 |
| --- | --- | --- | --- |
| 单元与包契约 | 各包 `tests/`、`pyproject.toml` 中的 pytest dev 依赖 | 公开导出、配置校验、状态迁移、依赖及错误契约 | 以实际执行和断言作证。 |
| 集成 | `llm-channel` 的假 SDK、`agent-work` 的本地 SQLite / ZeroMQ、DeepAgents 和 Personal Agent 的 MCP 测试 | 持久化、协议、生命周期、审批和失败恢复 | 默认使用本地进程或协议一致的替身。 |
| 端到端与安装 | `personal-agent/tests/test_e2e_offline.py`、[验证地图](verification-map.md) 和发布工作流 | 目标、审批、重启、CLI 与构建产物可用性 | 实时 Provider 和其他平台的运行须分别记录。 |

<!-- sd-section: selection-and-acceptance -->
## 2. 选择与验收

- 本地先验证变更包，再按 manifest 的直接与传递依赖选择下游。影响范围不清楚时运行相关包全集。CI 始终执行九包矩阵。
- 行为、契约和持久化变更应落实相应成功路径、错误、权限、取消或兼容场景。回归测试应区分修复前后可观察结果。已有用例能够覆盖时可直接复用。
- 探查测试收集和跳过原因。缺失或全部跳过的适用测试需要明确披露。文档改动可按实际影响缩小检查范围。

<!-- sd-section: fixtures-and-environment -->
## 3. 夹具与外部环境

- 使用 `tmp_path` 或 `TemporaryDirectory` 隔离文件和 SQLite，使用确定性时钟及脚本化 fake model 驱动行为。ZeroMQ 和 MCP 测试隔离端点并由其拥有者清理会话与进程。
- `llm-channel/tests/test_live.py` 的真实 ping 需要对应 `SPAWN_JOIN_LIVE_OPENAI` 或 `SPAWN_JOIN_LIVE_ANTHROPIC` 开关及授权凭据。默认测试使用离线环境，不读取真实用户数据或向外部服务写入。
- 间歇失败保留首次失败证据，诊断输入、时序、平台及共享状态。需要暂时豁免时走 [技术债](technical-debt.md#3-责任例外与退出) 的记录和退出流程。

<!-- sd-section: maintenance-and-evidence -->
## 4. 维护与证明

改动 runner、依赖、夹具或测试选择时，同时核对 CI 和受影响契约。验证记录关联候选版本、实际命令、工作目录、结果、运行条件与未覆盖场景，随同一 PR 和 CI 留存。
