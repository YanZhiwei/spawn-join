# Delivery slice plan

## Identity and approval

- Delivery run / canonical path: `agent-deepagents-p2-20261202` / `.specify/delivery/agent-deepagents-p2-20261202/`
- Feature / spec / plan / tasks: `specs/020-agent-deepagents-p2/spec.md` / `plan.md` / `tasks.md`
- Baseline HEAD / relevant working-tree changes: `5a08419097cc338f5c24afff98ae7b4d9d417ca5`; only ignored `specs/` and Delivery run artifacts
- Design approval: plan gate approved by user on 2026-12-02; approved snapshot is plan/research/data-model/contract/quickstart/ADR-0020
- Artifact policy: ephemeral
- Planning timestamp: 2026-12-02

## Execution and publication decision

- `pr_slicing` request: auto
- Internal review slicing: multiple
- Execution mode: stacked
- Merge mode (legacy alias): stacked
- Publication mode: stacked
- Publication grouping: one PR/layer, two ordered layers
- Publication authorization: pending — slice approval does not authorize remote publication
- Target branch: `main`
- Integration branch: N/A
- Stack provider: manual
- Slice merge method: squash
- Final merge method: squash
- Target sync method: merge
- Merge queue: no
- Delete branch after merge: yes
- Freeze integration before final review: yes
- Why this execution/publication choice: `pr_slicing: auto`, both slices are `standalone` in a linear dependency order (S1 → S2), and the project config uses manual stacks with squash merge; therefore the auto rule resolves to stacked execution and stacked publication. A future user may choose to publish one PR instead, but this plan records the auto-derived topology.

## Slice table

| ID | Goal | Kind | Depends on | Task IDs | Paths | Trunk-safe | Flag | Merge order | Publication group |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S1 | 配置错误与运行期委派错误分离 | behavior | - | T001–T008, T015 | `errors.py`, `__init__.py`, `README.md`, `README.en.md`, `test_public_api.py`, `test_execution.py`, ADR-0020 | standalone | - | 1 | P1 |
| S2 | MCP 内部记录/导入/docstring/不变量整理 | behavior-preserving | S1 | T009–T014, T016–T018 | `mcp/_config.py`, `_selection.py`, `_session.py`, `_types.py`, MCP tests, README | standalone | - | 2 | P2 |

## Publication groups

| Group | Kind | Internal slices | Remote base/head shape | Publication artifact | Issue relation | Authorization |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | layer | S1 | `main` → S1 branch | one PR | N/A（无 Issue） | pending |
| P2 | layer | S2 | P1 branch → S2 branch, retarget to `main` after P1 merge | one PR | N/A（无 Issue） | pending |

## Slice details

### S1 — 配置错误与运行期委派错误分离

- Acceptance outcome: `AgentError`/`AgentRuntimeError` are exported; queue-full/timeout are runtime-only; config errors stay under `AgentConfigurationError`; `LLMCallError` remains independent; README migration is present.
- Task IDs: T001, T002, T003, T004, T005, T006, T007, T008, T015
- Expected paths: `packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/errors.py` (modify), `__init__.py` (modify), `packages/infra/agent-deepagents/README.md` and `README.en.md` (modify), `packages/infra/agent-deepagents/tests/test_public_api.py` and `test_execution.py` (modify), `docs/decisions/agent/0020-deepagents-error-taxonomy.md` (modify verification), `docs/decisions/README.md` (modify index)
- Trunk-safe: standalone
- Publication group: P1
- Evidence: no dependency on MCP source; targeted API/execution tests plus package import/type checks prove the prefix.
- Target verification: `uv run --locked --no-sync --directory packages/infra/agent-deepagents pytest -c pyproject.toml tests/test_public_api.py tests/test_execution.py -q`; `uv run --locked --no-sync --directory packages/infra/agent-deepagents pyright --project pyproject.toml src tests`
- Flag: N/A
- Integration checkpoints: N/A
- Risk probes: assembly/composition — public import/classification tests (T003/T004); concurrency N/A (no controller change); recovery N/A (no persistence/restart).
- Review focus: exact inheritance, exported names, message/`__cause__` preservation, README migration.
- Not in this slice: MCP internal cleanup (S2).
- Rollback: revert S1 commit; no data migration.
- Diff budget: ~7 files, under 400 changed lines.

### S2 — MCP 内部记录/导入/docstring/不变量整理

- Acceptance outcome: MCP modules use package-internal `Configuration` without `reportPrivateUsage`; explicit invariant `RuntimeError`; docstrings consistent; existing MCP config/selection/lifecycle behavior and public `McpTools` unchanged.
- Task IDs: T009, T010, T011, T012, T013, T014, T016, T017, T018
- Expected paths: `packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/_config.py`, `_selection.py`, `_session.py`, `_types.py` (modify); `packages/infra/agent-deepagents/tests/test_mcp_*.py` (modify); `README.md`/`README.en.md` if MCP notes need alignment
- Trunk-safe: standalone
- Publication group: P2
- Evidence: MCP is optional and its public `McpTools`/report/error classes are unchanged; targeted config/selection/lifecycle tests and the package gate prove the prefix.
- Target verification: `uv run --locked --no-sync --directory packages/infra/agent-deepagents pytest -c pyproject.toml tests/test_mcp_config.py tests/test_mcp_selection.py tests/test_mcp_lifecycle.py tests/test_mcp_loading.py -q`; `pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-agent-deepagents`
- Flag: N/A
- Integration checkpoints: N/A
- Risk probes: assembly — MCP `open_mcp_tools` config/selection tests; recovery — lifecycle cleanup/optional-failure tests; concurrency N/A (MCP startup remains sequential).
- Review focus: no public MCP type/behavior change, cause-chain preservation, safe invariant messages, docstring-only language changes.
- Not in this slice: `ExceptionGroup` refactor, diagnostics event ownership, rubric report.
- Rollback: revert S2 commit; no data migration.
- Diff budget: ~6 files, under 400 changed lines.

## Coverage and validation

- Task coverage: all T001–T018 mapped exactly once; T001–T008/T015 → S1; T009–T014/T016–T018 → S2.
- Requirement coverage: FR-001–FR-006 → S1; FR-007–FR-010 → S2; FR-011 → both targeted tests + T016.
- Classification coverage: S1/S2 standalone; target commands above.
- Behavioral probe coverage: S1 assembly public API tests; S2 assembly/recovery MCP tests; concurrency N/A with reason.
- Dependency order: linear S1 → S2; acyclic.
- Publication coverage: S1 → P1; S2 → P2; both layer groups; no rollup.
- Budget exceptions: none; both slices under `slice_warn_files=20` and `slice_warn_lines=400`.
- Policy compatibility: target `main` with squash; manual stack fallback; branch deletion requires retargeting P2 to `main` after P1 merge.
- User authorization boundary: slice approval is separate; publication remains pending.
- Open decisions: none in the plan; the user may reject stacked publication at the gate and request a replan to single.

## Merge and publication plan

- Execution order: S1 → S2.
- Ralph branch/topology: ordinary slice branches; S1 based on `main`; S2 based on S1.
- Per-slice merge: squash S1 into `main`; retarget S2 to `main` after P1 merge (or keep the stack provider's parent-branch rule), verify S2 CI, then squash S2.
- Publication groups: P1 = S1; P2 = S2.
- Final rollup: N/A (stacked layers; squash per layer).
- Target sync: merge `main` into the active slice branch before its merge if the base advances.
- Queue/freeze: no queue; freeze before final review.
- Issue closure: N/A; no Issue.
- Rollback per slice/group: revert the squash commit; no data migration.

## Approval record

- SLICE_PLAN_VERDICT: ready
- SLICE_PLAN_FINGERPRINT: sha256:11ef785ad87ed7dc4144273c50f87bde9daa5ae8bd07f9864e5f4ae6cdee52e7 (method: SHA-256 over this file excluding approval-record mutable lines)
- SLICE_APPROVAL: approved
- Approved by: user (human; replied 批准 at the slice gate)
- Choice / accepted risks: approve — stacked execution and publication with layers P1/P2; accepts manual stacked merge/retarget risk
- Approved execution mode: stacked
- Approved publication mode: stacked
- Approved publication groups: P1 = S1; P2 = S2
- Publication authorization: pending
- Approved mode / snapshot: sha256:11ef785ad87ed7dc4144273c50f87bde9daa5ae8bd07f9864e5f4ae6cdee52e7 (unchanged plan)
- Approved at: 2026-12-02
