<!-- DELIVERY_CURRENT_OUTCOME_BEGIN -->
## Current delivery outcome

- **delivery_run**: agent-deepagents-p2-20261202
- **lane**: feature
- **status**: delivered
- **outcome**: merged
- **provider**: github
- **repository**: yanzhiwei/spawn-join
- **number**: 119
- **pull_request**: https://github.com/yanzhiwei/spawn-join/pull/119
- **reviewed_head**: 45d80f8e862995d880402d7c1f94e8f6f6abeb73
- **original_pr_head**: 4ce1bea4220d6905955287a3df10718c655d36fd
- **published_head_proof**: published-evidence-archive
- **base_revision**: a8d603d0aa43e032aace48716f6928abdfd3dd09
- **merged_revision**: bd83e191422822188549ec240e9e030e6f93d060
- **effective_head**: bd83e191422822188549ec240e9e030e6f93d060
- **merged_at**: 2026-12-02T18:05:41Z
- **observed_at**: 2026-12-02T18:07:25.259300Z
- **outcome_recorded_at**: 2026-12-02T18:07:25.259300Z
- **verification_file**: .specify/delivery/agent-deepagents-p2-20261202/runtime/observed-pr.json
- **merge_proof**: evidence-archive
<!-- DELIVERY_CURRENT_OUTCOME_END -->

## Historical validation snapshots

<!-- Existing validation, review, CI, and limitation content below is retained verbatim as historical evidence. -->

# Agent DeepAgents P2 交付验证证据

- **delivery_run**: agent-deepagents-p2-20261202
- **lane**: feature
- **evidence_path**: .specify/delivery/agent-deepagents-p2-20261202/evidence.md
- **exploration_path**: .specify/delivery/agent-deepagents-p2-20261202/exploration.md
- **status**: active (historical snapshot before PR outcome)
- **base_revision**: 5a08419097cc338f5c24afff98ae7b4d9d417ca5
- **reviewed_head**: 45d80f8e862995d880402d7c1f94e8f6f6abeb73
- **original_pr_head**: 4ce1bea4220d6905955287a3df10718c655d36fd
- **content_fingerprint**: sha256:ecfee3825356b17dfcd819101316f64a9ad50b657a742ffc7877e65c08b6afdb（方法：`P2-outgoing-v1`，对 base..reviewed_head 的 17 个变更路径逐文件 SHA-256 排序汇总）
- **requirements_fingerprint**: sha256:d9ef6bcd7e4c3eb226dcf7f0262c61945c9c9ce094aefb935d12d18f001205d1（方法：`P2-requirements-v1`，覆盖 Spec、Tasks、AGENTS、Constitution、错误契约）
- **method_identity**: builtin reviewer contract `.specify/extensions/review/templates/reviewer.md`；最终 outgoing-diff Review 由独立 fresh-context reviewer 执行
- **repository_checks**: 本地全量包质量门和 quickstart 见下表；远端 `Quality` workflow run 46935261834 在 PR head `4ce1bea` 上全部通过（Governance、package matrix、Quality Gate）
- **pull_request**: https://github.com/YanZhiwei/spawn-join/pull/119
- **published_head**: 4ce1bea4220d6905955287a3df10718c655d36fd
- **reviewed_diff_archive**: .specify/delivery/agent-deepagents-p2-20261202/runtime/published-head.diff
- **reviewed_diff_archive_sha256**: b7845026bb0591ea8fbeacbfa01d83d1a808d77b35ad2ea874a257604959ec7b
- **reviewed_diff_archive_base**: a8d603d0aa43e032aace48716f6928abdfd3dd09
- **reviewed_diff_archive_head**: 4ce1bea4220d6905955287a3df10718c655d36fd
- **reviewed_diff_archive_reviewed_head**: 45d80f8e862995d880402d7c1f94e8f6f6abeb73

## 历史证据快照

- **observed_at**: 2026-12-03（本地验证时点）
- **scope**: `spawn-join-agent-deepagents` 公共错误层级和 MCP 内部边界；双语包 README；ADR-0020 与索引
- **reviewed content**: base `5a08419` 到 `45d80f8` 的 17 个路径；`specs/` 仍为本地忽略内容，不进入 Git
- **task closure**: T001–T018 全部有独立 commit 和 task-close receipt；`require --kind task-closure` pass
- **converge**: converged，0 findings，`tasks.md` 未改
- **simplify**: none，无候选
- **docs sync**: unchanged；包 README 已更新，无生成投影

## 验证证据

| 检查 | 工作目录 | 命令 | 结果 | 证据 |
|---|---|---|---|---|
| 全量包质量门 | 仓库根 | `pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-agent-deepagents` | exit 0；Black、isort、Ruff、Pyright strict、pytest 321 passed、wheel/sdist、隔离安装、`pip check`、MCP extra probe 全部通过 | `runtime/final-full-gate.log` |
| docs | 仓库根 | `pwsh -NoProfile -File scripts/quality.ps1 -Check docs` | exit 0；222 shared files，1061 local links | `runtime/decision-finalize-docs.log` |
| quickstart | 仓库根 | `uv sync --locked --extra mcp` + taxonomy probe | exit 0；`error taxonomy ok` | `runtime/T018-quickstart.log` |
| 目标测试 | 仓库根 | `pytest tests/test_public_api.py tests/test_execution.py tests/test_mcp_config.py tests/test_mcp_selection.py -q` | 83 passed | `runtime/T018-targeted.log` |
| MCP lifecycle | 仓库根 | `pytest tests/test_mcp_lifecycle.py -q` | 35 passed | `runtime/T018-lifecycle.log` |
| MCP 全量 | 仓库根 | `pytest tests/test_public_api.py tests/test_mcp_config.py tests/test_mcp_selection.py tests/test_mcp_lifecycle.py tests/test_mcp_loading.py -q` | 99 passed | `runtime/T013-tests.log` |
| 优化模式不变量 | 仓库根 | `python -O -m pytest tests/test_mcp_loading.py -q` | 5 passed | `runtime/T012-opt.log` |
| diff/status | 仓库根 | `git diff --check` / `git status --short --branch` | exit 0；工作区干净 | `runtime/T017-diff-status.log` |

基线为 316 passed；最终 321 passed，未减少测试覆盖。全量门在本机应用控制策略下使用同版本 Black/isort 纯 Python 模块和 `python -m pyright`，未改变源码、锁文件或配置字节。

## Review 结果

- **REVIEW_VERDICT**: pass（独立 reviewer，六维全部 pass，coverage complete）
- **reviewed_head**: 45d80f8e862995d880402d7c1f94e8f6f6abeb73
- **findings**:
  - F-1 resolved：ADR-0020 移除本地 `specs/` 引用，保持 Proposed。
  - F-2 dismissed：`AgentConfigurationError` 的广义措辞与 MCP 既有错误类的边界是既有设计，本次未回归；MCP 文档单独说明。
  - F-3 resolved：修复提交 `94a96ad` 为 test-only，避免私有名静态访问并恢复参数化；`e1b84ce` 是 amend 前身，不在最终历史。
- **native review report**: `runtime/final-review-report.md`
- **quality/standards receipts**: `runtime/result-quality.json`、`runtime/result-standards.json`

## ADR

- ADR-0020 `docs/decisions/agent/0020-deepagents-error-taxonomy.md` 状态为 **Proposed**，已加入 `docs/decisions/README.md` 索引。
- Decision check pass；最终 Accepted 决定由维护者在 reviewed HEAD 上明确记录，本次未自行采纳。

## Limitations / 限制

- 远端 PR 事件未排队 check；同一 `Quality` workflow 通过 `workflow_dispatch` 在 PR head `4ce1bea` 上运行成功（run 46935261834），并以该真实成功的 `Quality Gate` 结果满足 required check。
- 未运行真实外部 MCP 服务；MCP 生命周期由本地 fixture 和 wheel probe 覆盖。
- 未验证 personal-agent 应用层调用；本次只改变包公共错误层级和内部 MCP 边界。
- ADR-0020 仍为 Proposed；接受状态不在本证据中冒充。

## 变更路径（base..reviewed_head）

```text
.specify/delivery/agent-deepagents-p2-20261202/decision-context.md
.specify/delivery/agent-deepagents-p2-20261202/exploration.md
.specify/delivery/agent-deepagents-p2-20261202/slices.md
docs/decisions/README.md
docs/decisions/agent/0020-deepagents-error-taxonomy.md
packages/infra/agent-deepagents/README.en.md
packages/infra/agent-deepagents/README.md
packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/__init__.py
packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/errors.py
packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/__init__.py
packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/_config.py
packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/_selection.py
packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/_session.py
packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/_types.py
packages/infra/agent-deepagents/tests/test_execution.py
packages/infra/agent-deepagents/tests/test_mcp_loading.py
packages/infra/agent-deepagents/tests/test_public_api.py
```
