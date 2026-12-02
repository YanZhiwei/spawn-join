# Decision Context — agent-deepagents P2

- lane: feature
- delivery_run: agent-deepagents-p2-20261202
- baseline HEAD: `5a08419097cc338f5c24afff98ae7b4d9d417ca5`
- artifact_language: 简体中文

## Active constraints

| Source | Status | Constraint | Affected paths |
|---|---|---|---|
| `.specify/memory/constitution.md` I–V | binding | 明确职责、公共契约、可测试类型、最小改动和证据 | `errors.py`、`__init__.py`、MCP 私有模块 |
| `AGENTS.md` 0.1 / 1 / 4 | binding | 公共 API 变化走 Feature；保留旧调用方语义需迁移方案；包边界与文档同步 | 整个 run |
| ADR-0010 | Accepted | 包保留稳定错误类型、原生资源所有权；公共契约以 README/`__init__.py` 为准 | `errors.py`、README |
| ADR-0014 | Proposed | P1 seam（rubric、backend 报告、HITL）不在本次改动范围 | 不改 |
| ADR-0017 | Accepted | MCP 可选 helper 的配置/资源边界；不新增 Distribution | `mcp/*` |
| `docs/architecture/package-boundaries.md` | binding | MCP 仍属于 agent-deepagents 的可选命名空间；公共导出显式 | `mcp/*`、`__init__.py` |

## Superseded / historical context

- P1 已完成并合入 `main`：装配计划集中、报告拆分、测试夹具合并。P2 不重复 P1 的设计。
- 历史 ADR-0010 没有单独规定“配置错误 vs 运行期错误”的根类型；当前实现把二者混在
  `AgentConfigurationError` 下，是需要决策的契约缺口。

## Conflicts and open decisions

| 问题 | 当前证据 | 影响 | 需要的决定 |
|---|---|---|---|
| 运行期委派错误是否继续继承 `AgentConfigurationError` | `DelegationQueueFullError`、`DelegationTimeoutError` 当前继承配置基类；README 称其“装配期配置错误基类” | 宿主 `except AgentConfigurationError` 会误捕运行期队列满/超时 | 新增 `AgentRuntimeError` 并迁移；是否保留过渡双继承 |
| `UnsupportedSyncDelegationError` 的语义 | 在运行时 `task` 调用时抛出，但原因是宿主使用了不支持的同步执行 | 归入配置/运行期会影响捕获语义 | 保持配置错误，或归入运行期；计划中明确 |
| 是否保留旧基类捕获 | 当前版本 `0.0.1.dev0`，ADR-0010 记录没有既有发布消费者 | 影响是否可以做干净破坏性变更 | 采用 0.1.0 前干净拆分，README 记录迁移 |
| MCP 私有记录跨模块引用 | `_selection.py`、`_session.py` 从 `_config.py` 导入 `_Configuration` 并抑制 pyright | 维护负担、命名边界不清 | 改为包内非公共 `Configuration`，或移到共享内部类型模块 |
| MCP 异常链是否改 `ExceptionGroup` | 当前手工维护 `__cause__`/`__context__`，有测试覆盖 | 公共错误形状变化、迁移成本高 | 本次明确排除，保留现有语义 |

## Missing evidence

- 没有真实发布消费者或外部兼容性样本；依据 ADR-0010 的“当前没有既有发布消费者”判断迁移成本。
- 没有上游对错误分类的强制标准；本项目以稳定、可区分和脱敏为目标。
- 没有 MCP 异常链的跨版本兼容证据；因此本次不改变它。

## Resolve mode (pre-plan)

| Decision | Resolution | Source |
|---|---|---|
| 错误层级 | 干净拆分：`AgentError` 根；配置与运行期委派分支；无双继承 | Plan / ADR-0020 |
| `UnsupportedSyncDelegationError` | 保留在 `AgentConfigurationError` | Plan / ADR-0020 |
| `LLMCallError` | 保持独立，不并入 `AgentError` | Spec / Plan |
| MCP 内部记录 | `_Configuration` → 包内 `Configuration`，不公开 | Plan / research.md |
| MCP 断言 | 显式 `RuntimeError`；不改异常原因链 | Plan / research.md |
| MCP docstring | 统一英文；README 继续双语 | Plan / research.md |
| ADR | 新增 Proposed ADR-0020，更新索引 | `docs/decisions/agent/0020-deepagents-error-taxonomy.md` |

无剩余冲突；`LLMCallError` 和 MCP 公共错误类的现有继承不在本次改变。

DECISION_CONTEXT_PATH: .specify/delivery/agent-deepagents-p2-20261202/decision-context.md
LANE: feature
DELIVERY_RUN: agent-deepagents-p2-20261202
