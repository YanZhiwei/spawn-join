# Exploration and scope packet — agent-deepagents P2

## Request and investigation

- Request and desired outcome: 继续 P2：让宿主能区分“装配期配置错误”和“运行期委派错误”，并清理 MCP
  私有模块中已被 P1 分析标记的边界问题；保持 MCP 资源生命周期和异常原因链不变。
- Artifact language: 简体中文（项目治理与本次请求均为中文）
- Delivery run / canonical packet path: `agent-deepagents-p2-20261202` /
  `.specify/delivery/agent-deepagents-p2-20261202/exploration.md`
- Feature location / Bug slug: 尚未创建 Feature 目录；由 Specify 决定实际 `specs/` 路径
- Investigation: existing capability / contract refinement（不是新子系统）
- Provisional lane / recommended lane: Feature / Feature。公共错误基类和导出变化影响宿主捕获语义，
  需要 Spec、Plan、Tasks 与设计门。
- Baseline HEAD / relevant working-tree changes: `5a08419097cc338f5c24afff98ae7b4d9d417ca5`；
  工作区干净，无未提交改动。
- Governing instructions / ADRs: `AGENTS.md`、Constitution、ADR-0010、ADR-0014、ADR-0017、
  `docs/architecture/package-boundaries.md`。
- Tools / fallback / freshness limitations: 使用当前源码、测试、README 和 ADR 直接检索；
  `.codegraph/` 未初始化，未使用调用图。未查询外部参考：这是现有公共契约的本地细化，
  没有引入新机制；外部检索不会改变范围。

### Outcome and problem framing

当前 `AgentConfigurationError` 的 docstring 和 README 都把自身定义为“装配期配置错误基类”，但
`DelegationQueueFullError` 和 `DelegationTimeoutError` 是运行期状态，仍然继承它。宿主如果按
“配置错误”捕获，会把队列满和 deadline 误当成装配失败。P2 的目标是让两类失败在类型层面可区分，
并保留原有错误消息脱敏和 `__cause__` 诊断语义。

第二个目标是内部可维护性：MCP 的 `_Configuration` 被同包其他模块导入时触发
`reportPrivateUsage` 抑制；MCP 源码 docstring 使用中文而其余源码使用英文；`_session.py` 用
`assert` 保护运行期不变量。它们不改变 MCP 的公共资源契约。

可检查的成功条件：

1. 宿主可以分别捕获 `AgentConfigurationError` 和新的运行期基类；队列满/超时不再被前者捕获。
2. `spawn_join_agent_deepagents.__all__` 和 README 反映新契约；旧配置错误子类语义不变。
3. MCP 模块不再用私有名字跨模块导入或 `pyright: ignore[reportPrivateUsage]`；现有 MCP 测试通过。
4. 包级质量门、Pyright strict 和 316 个现有测试继续通过；新增针对错误层级的测试。

已建立的约束/偏好：保留错误消息的脱敏和 `__cause__`；不改 MCP 的上下文生命周期、异常原因链、
工具选择、资源关闭顺序；不新增 Distribution；不改变 P1 的装配计划结构。

## Concepts, boundaries, and research questions

| Term | Meaning in this request / authoritative source | Ambiguity or excluded meaning |
|---|---|---|
| 配置错误 | 调用 `build_supervisor` 前/期间可修正的输入问题；`AgentConfigurationError` | 不包含运行期队列满、超时、父级取消 |
| 运行期委派错误 | 图已经运行后由 `DelegationController` 产生的可恢复失败 | 不包含模型 Provider 错误（已有 `LLMCallError`） |
| MCP 私有记录 | `mcp` 包内部共享的已校验配置快照 | 不属于公共 API；不改变 `McpTools`/报告 |
| 异常原因链 | 原始 SDK/上游异常通过 `__cause__`/`__context__` 供受控诊断 | 本次不改为 `ExceptionGroup` |

- Domain boundary: 只改 `spawn-join-agent-deepagents` 包；不改模型适配包、Core、MCP SDK 或宿主应用。
- 版本边界：包当前 `0.0.1.dev0`，ADR-0010 记录没有既有发布消费者；可以在 0.1.0 前做一次干净的
  公共契约调整，但仍需 README 迁移说明。

| Question / decision affected | Evidence and source identity | Conclusion / conflicting evidence | Remaining gap, impact, and next owner |
|---|---|---|---|
| 队列满/超时是否属于配置错误 | `errors.py:16-41`；README `730-746`；`test_public_api.py:25-43` | 否；当前继承关系与文档矛盾 | 计划决定新基类与过渡策略 |
| 是否保留旧 `except AgentConfigurationError` 兼容 | ADR-0010:174-175；当前版本 0.0.1.dev0 | 无发布消费者，可干净拆分；仍需 README 说明 | Plan 决定是否加一个版本的过渡双继承 |
| `UnsupportedSyncDelegationError` 归哪类 | `execution.py:265-274`：在同步 `task` 调用时抛出 | 根因是宿主执行方式不受支持；可归配置/用法错误 | Plan 明确并加测试 |
| MCP `_Configuration` 是否提升为公共类型 | `_config.py:37-44`；`_selection.py:16-20`；`_session.py:21-28` | 不需要公共类型；只是包内共享 | Plan 选择重命名或共享内部模块 |
| MCP `assert` 是否保留 | `_session.py:69,102` | 是内部不变量，但 `-O` 会移除；可在不改变错误契约下显式化 | Plan 决定是否纳入本次 |
| MCP 异常链是否重构 | `_session.py:108-137`；README `734-735`；现有测试 | 现有语义明确且有测试；本次不改 | 明确排除 |

## Findings

- 事实：`AgentConfigurationError` 当前包含 10 个直接子类，其中 2 个是运行期状态，1 个是同步用法错误。
- 事实：README 和 `errors.py` 的文档把基类描述为装配期配置错误；测试把当前继承关系固定为契约。
- 事实：MCP 私有记录跨模块使用并带 `pyright: ignore[reportPrivateUsage]`，是明确的维护性信号。
- 事实：MCP `assert` 和异常链有测试覆盖；重构异常链会改变公共错误形状，本次排除。
- 推荐：新增 `AgentError` 根和 `AgentRuntimeError`，把队列满/超时迁移到运行期基类；保留配置错误
  子类的现有语义。MCP 只做内部命名/导入/docstring/断言清理，不改资源行为。
- 未知：是否需要一个版本的过渡双继承；是否将 `UnsupportedSyncDelegationError` 归为运行期；
  这些由 Plan 结合 ADR 和测试决定，不阻塞范围讨论。

## Current directory tree

```text
D:/Repos/spawn-join/
├── packages/infra/agent-deepagents/
│   ├── src/spawn_join_agent_deepagents/
│   │   ├── __init__.py                 # 公共导出；当前错误类型全部导出
│   │   ├── errors.py                   # 错误层级与消息契约
│   │   ├── execution.py                # 委派控制器与运行期错误抛出点
│   │   └── mcp/
│   │       ├── _config.py              # 严格 JSON、策略、_Configuration
│   │       ├── _selection.py           # 跨模块导入 _Configuration
│   │       ├── _session.py             # MCP 客户端、assert、异常链
│   │       └── _types.py               # McpTools/报告/错误
│   ├── tests/
│   │   ├── test_public_api.py          # 当前错误继承契约
│   │   ├── test_execution.py           # 队列/超时/取消行为
│   │   ├── test_mcp_*.py               # MCP 配置、选择、生命周期
│   │   └── test_package.py             # 包元数据
│   └── README.md / README.en.md        # 公共 API、错误、限制
├── docs/decisions/agent/0010...        # 包边界与模型/委派契约
├── docs/decisions/agent/0017...        # MCP 可选集成
└── .specify/delivery/agent-deepagents-p2-20261202/
    ├── decision-context.md
    └── exploration.md
```

## Current flow

`build_supervisor` 读取 `SupervisorSpec` → 解析模型、装配计划、Middleware/子代理 → `StateBackend`/
宿主资源 → `create_deep_agent`。错误在装配期由 `errors.py` 的配置子类抛出；
图运行后 `DelegationPolicyMiddleware` 捕获 `task` 调用 → `DelegationController` 限制并发/队列/
deadline → 队列满或超时时抛出 `DelegationQueueFullError`/`DelegationTimeoutError`。

MCP 路径：`open_mcp_tools` → `_config.read_configuration`（严格 JSON → `_Configuration`）→
`_session.open_catalog`（逐服务适配器、启动预算、清理）→ `_selection.select_tools` →
`McpTools`。`_Configuration` 是三条路径共享的内部记录，不是公共导出。

## Project history and external references

| Source / repository | Issue / PR / commit / version | Read paths and evidence | Relevance / adopted idea | Rejected parts / constraints / scope impact |
|---|---|---|---|---|
| SpawnJoin | `4bdd09d` / PR #115 | P1 合并记录、`_assembly_plan.py`、`_reporting.py` | P1 已完成；P2 不重复装配计划重构 | 不重开 P1 范围 |
| SpawnJoin | ADR-0010 | `docs/decisions/agent/0010...` | 包边界、无既有消费者、稳定错误类型 | 不在其他包复制错误层级 |
| SpawnJoin | ADR-0017 | `docs/decisions/agent/0017...` | MCP 属于现有包的可选命名空间 | 不新增 Distribution、不改资源边界 |
| Python stdlib | `ExceptionGroup` / `except*` | 当前 3.11 支持 | 长期可读性选项 | 本次不改变 MCP 异常形状 |

- Search coverage: 当前包源码/测试/README；ADR-0010/0014/0017；`errors.py` 所有引用。
- External research: skipped with reason — existing local contract refinement, no new mechanism.
- Evidence gaps: 无发布消费者样本；以 ADR-0010 的历史记录为准，属于非阻断限制。

## Options and candidate change tree

1. **干净拆分（推荐）**：新增 `AgentError` 根，`AgentConfigurationError(AgentError)` 保持配置分支，
   新增 `AgentRuntimeError(AgentError)`；队列满/超时迁移到运行期分支。更新导出、README、测试。
   代价是 0.1.0 前的公共捕获语义变化。
2. **过渡双继承**：`DelegationQueueFullError`/`Timeout` 同时继承 `AgentRuntimeError` 和
   `AgentConfigurationError`，保留旧捕获。兼容性最好，但语义仍模糊，且会让“运行期错误不是配置错误”
   的目标失效。
3. **只做 MCP 内部清理**：不解决 P2-1 的公共分类问题，只降低 MCP 维护成本。拒绝作为全部 P2。

推荐选项 1；如果设计门要求更保守，可在一个版本内采用选项 2 的过渡别名，但需要明确退场条件。

```text
D:/Repos/spawn-join/
├── packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/
│   ├── errors.py                         [预计修改] 新增 AgentError/AgentRuntimeError，迁移队列/超时
│   ├── __init__.py                       [预计修改] 显式导出新基类
│   └── mcp/
│       ├── _config.py                    [预计修改] _Configuration 改名/共享内部记录；docstring 英文化
│       ├── _selection.py                 [预计修改] 去除私有名导入和 pyright 抑制
│       └── _session.py                   [预计修改] 去除私有名导入；评估 assert 显式化
├── packages/infra/agent-deepagents/tests/
│   ├── test_public_api.py                [预计修改] 配置/运行期继承断言
│   ├── test_execution.py                 [预计修改] 队列/超时错误分类
│   └── test_mcp_*.py                     [预计修改] 如内部改名触及测试导入
└── packages/infra/agent-deepagents/README.md / README.en.md
                                          [预计修改] 错误行为、兼容性说明
```

## Scope, risks, and verification

- Included / excluded scope:
  - Included: P2-1 错误层级/导出/README/测试；P2-2 MCP 私有记录命名与导入、docstring 语言、
    内部断言可读性。
  - Excluded: MCP 异常链改 `ExceptionGroup`、诊断事件所有权、rubric 报告首项问题、
    `spawn-join-llm-provider-langchain` 依赖元数据、任何运行时资源生命周期变化。
- Interfaces, compatibility, migrations, security:
  - 公共 API：新增 `AgentError`/`AgentRuntimeError` 导出；`AgentConfigurationError` 的配置子类不变；
    队列/超时不再属于配置分支（或按设计门决定过渡双继承）。
  - 无持久化/数据迁移；错误消息仍脱敏；`__cause__` 保留。
  - MCP 公共类型不变；内部记录改名不影响 `McpTools`。
- Verification:
  - `pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-agent-deepagents`
  - `uv run --locked --no-sync --directory packages/infra/agent-deepagents pytest -c pyproject.toml ...`
  - 新增：`DelegationQueueFullError`/`Timeout` 不是 `AgentConfigurationError` 的测试；
    `AgentConfigurationError` 仍是配置子类；导出/README 一致性；MCP 现有生命周期测试。
- Decision blockers / questions:
  - 选项 1（干净拆分）是否接受？还是需要选项 2 的过渡双继承？
  - `UnsupportedSyncDelegationError` 归配置还是运行期？
  - MCP `assert` 是否本次显式化，还是保留为内部不变量？
  这些都会改变公共契约或改动范围，请在 scope approval 中明确。

## Checkpoint record

- EXPLORATION_VERDICT: ready
- Evidence location: `.specify/delivery/agent-deepagents-p2-20261202/exploration.md`
- SCOPE_APPROVAL: pending

## Plan checkpoint

- Presented at HEAD `5a08419097cc338f5c24afff98ae7b4d9d417ca5`
- Method: SHA-256 over each exact file's bytes; ordered manifest below
- `specs/020-agent-deepagents-p2/spec.md` — `ea531b72bf0408d71e44872fdc955c759ac83b1e0977d384064d1594df3e812c`
- `specs/020-agent-deepagents-p2/plan.md` — `f21b95a84cf3964d85c57a3f0dda0c4893048b0098591bad922f0fc6e6ff89fb`
- `specs/020-agent-deepagents-p2/research.md` — `a472f9db459c755f2a03c7b3e1866d4742dadccf9b97e036bddbea08bf794eb9`
- `specs/020-agent-deepagents-p2/data-model.md` — `094746b44cfc76bea99688317b42738d2ba5cb08fcebbbad5b058e5c5af6b39d`
- `specs/020-agent-deepagents-p2/quickstart.md` — `d61c8a90720b61855a82376ade2939a241e31cb4adde75a5246c308c95dbb3ff`
- `specs/020-agent-deepagents-p2/contracts/error-taxonomy.md` — `7310c9033c744ca524790d4c24bcd59c756135a10eea44d46d63204b4c88a4a8`
- `docs/decisions/agent/0020-deepagents-error-taxonomy.md` — `729e7ad4d73b6453a4affc5057d70b650c5d14c870f1dbcca6f5524f97d7573a`

## Phase handoff (Feature Specify)

- Receiving owner: `speckit.specify`
- Input identity: this packet + `decision-context.md`; baseline `5a08419`; no working-tree changes.
- Required reading: `errors.py` 16-41、`__init__.py` 79-143、`test_public_api.py` 25-43、
  README 730-746、MCP `_config.py` 37-44、`_session.py` 21-28/69/102/108-137。
- Decisions needed at scope gate: option 1 vs option 2; `UnsupportedSyncDelegationError` placement;
  whether MCP assert explicitization is in scope.
- Excluded: MCP exception-chain redesign, diagnostics event ownership, other P3 items.
