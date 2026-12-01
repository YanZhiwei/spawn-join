<!-- DELIVERY_CURRENT_OUTCOME_BEGIN -->
## Current delivery outcome

- **delivery_run**: personal-agent-reposition-20261129
- **lane**: feature
- **status**: delivered
- **outcome**: merged
- **provider**: github
- **repository**: yanzhiwei/spawn-join
- **number**: 113
- **pull_request**: https://github.com/yanzhiwei/spawn-join/pull/113
- **reviewed_head**: e99837c5df887dba000cd1ec5c58b7ab9195a95d
- **original_pr_head**: 111bf462ee554e54befa0634701cf03e215b5113
- **published_head_proof**: published-evidence-archive
- **base_revision**: 1513740e3740aa25785c3e73e51617d75aed30bc
- **merged_revision**: 6513e45df0dbe4c8726164cb5119adeb53d754a4
- **effective_head**: 6513e45df0dbe4c8726164cb5119adeb53d754a4
- **merged_at**: 2026-12-01T15:51:08Z
- **observed_at**: 2026-12-01T15:52:10+00:00
- **outcome_recorded_at**: 2026-12-01T15:52:10+00:00
- **verification_file**: .specify/delivery/personal-agent-reposition-20261129/runtime/observed-pr.json
- **merge_proof**: evidence-archive
<!-- DELIVERY_CURRENT_OUTCOME_END -->

## Historical validation snapshots

<!-- Existing validation, review, CI, and limitation content below is retained verbatim as historical evidence. -->

# Personal Agent 产品身份与完整更名

- **delivery_run**: personal-agent-reposition-20261129
- **lane**: feature
- **evidence_path**: .specify/delivery/personal-agent-reposition-20261129/evidence.md
- **exploration_path**: .specify/delivery/personal-agent-reposition-20261129/exploration.md
- **base_revision**: e5959d754a7f61158c77cce720bf560b5ce31f04
- **reviewed_head**: e99837c5df887dba000cd1ec5c58b7ab9195a95d
- **original_pr_head**: pending
- **content_fingerprint**: 00ad741f3adc09b81c3c59146ab6172bba6b721543b258d82bd00df53673f45e
- **requirements_fingerprint**: 62909a9ec99e8b489ecd1edb2d5b21e24ea3c1f202da8adc6c4cdf213e1a6b31
- **method_identity**: builtin independent six-dimension review
- **repository_checks**: not-run，观测时为本机提交，GitHub Checks API 尚无该对象。发布后以每层 PR 的实际 Quality Gate 为准。
- **bug_slug**: not-applicable
- **pull_request**: pending
- **pr_body_path**: .specify/delivery/personal-agent-reposition-20261129/pull-request-S2.md
- **observed_at**: 2026-12-01T15:39:10.133076+00:00

## 范围及决策

个人智能体是面向个人目标、在受限工作区及人工授权范围内持续执行任务的本地宿主。应用路径为 `packages/apps/personal-agent`，发行名及命令为 `spawn-join-personal-agent`，公开导入为 `spawn_join_personal_agent`，新任务使用 `personal-agent.goal`。默认根目录后缀为 `spawn-join/personal-agent`，新版本可以恢复同根状态。旧入口和数据兼容已从范围中排除，旧数据由其拥有者保留。

维护者批准完整更名、两层切片和 S2 的原子更名差异规模例外，并于 2026-12-01 采纳 ADR-0019。实现的包职责、依赖、版本、许可证、25 项公开导出签名与授权边界已核对。

## 验收快照

| 层 | 已检查提交 | 实际验证 |
| --- | --- | --- |
| S1 | 38077335e2a364bc721cee560602ba2d876a528b | 原名应用 75 项测试，wheel 隔离安装与启动器正负例，文档、治理、静态与工具回归 |
| S2 | d6de1b46e8f3277cdf4e7e0735e9172aea135877 | 新名应用 76 项测试，独立 lock/sync、类型和构建、wheel 安装、真实 CLI、离线审批恢复与写入 |
| 最终集成 | e99837c5df887dba000cd1ec5c58b7ab9195a95d | 对采纳后的 ADR、索引和有序分支清单刷新 docs、governance、diff 及独立六维审查 |

独立切片检出共运行 18 项检查；最终 Quality 引用同一实现树上的这些原始结果，并增加 3 项最终提交检查。门禁回归 29 场景、治理回归 43 场景、静态回归 3 场景。九个发行包在 CI、质量配置和本地 runner 中一致。离线示例真实完成等待、审批、恢复、写入 notes.txt 和报告。临时根目录探针确认旧目录哨兵和文件列表保持原状。

## 独立审查

需求、代码质量、架构、正确性、安全与兼容性、测试有效性六项通过。T001-R1/R2 修复了启动器失败验证与健康源码掩盖损坏 wheel 的问题；T002-R01/R02/R03 修复了双语旧数据恢复、干净终端命令与正向审批绑定说明，均已独立复核关闭。Converge 无追加任务，Simplify 无候选。

最终报告 SHA-256 为 `ba4676cf5aa527c13927523ef5c1ceb964f10793ccb36fd9db8c757c59104486`，原生回执 SHA-256 为 `cbdfef3ff2b41312df1110cec9ace8d88972228ae2c1e30a11b8b4f0fe048d66`。内容指纹覆盖完整工作树、Git 索引及关联输入；需求指纹覆盖绑定的规格、设计与治理文件。

## 复核与验证限制

在仓库根运行 `pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-personal-agent` 及 `uv run --locked --directory packages/apps/personal-agent python examples/offline_run.py`。本地环境为 Windows / Python 3.11。真实模型及外部消费者未纳入验证。治理保留三条历史证据警告，均来自既有 Harness 记录。

## 发布与回滚

S1 先提交真实 wheel 门禁及 ADR 提案，S2 完成更名并发布本记录。两个 PR 顺序 squash 合入 main。回滚时先撤销 S2，再按需撤销 S1；回滚代码不会转换用户数据。

## GitHub 发布与合并核验

- **published_head**: 111bf462ee554e54befa0634701cf03e215b5113
- **reviewed_diff_archive**: runtime/published.diff
- **reviewed_diff_archive_sha256**: 825332c77c726b8c9c5f70760012cab05813e60cf52903454121a67c2ac59be3
- **reviewed_diff_archive_base**: 1513740e3740aa25785c3e73e51617d75aed30bc
- **reviewed_diff_archive_head**: 111bf462ee554e54befa0634701cf03e215b5113
- **reviewed_diff_archive_reviewed_head**: e99837c5df887dba000cd1ec5c58b7ab9195a95d
- **publication_observed_at**: 2026-12-01T15:52:10+00:00

| PR | 合并目标 | 通过的检查 | squash 提交 |
| --- | --- | --- | --- |
| [#112](https://github.com/YanZhiwei/spawn-join/pull/112) | main | [Quality Gate](https://github.com/YanZhiwei/spawn-join/actions/runs/46682003297/job/142768486751)，共 29 项 | `1513740e3740aa25785c3e73e51617d75aed30bc` |
| [#113](https://github.com/YanZhiwei/spawn-join/pull/113) | main | [Quality Gate](https://github.com/YanZhiwei/spawn-join/actions/runs/46683077824/job/142772681394)，共 29 项 | `6513e45df0dbe4c8726164cb5119adeb53d754a4` |

在首层 squash 后核对发布前缀与 main 的完整树一致，再更新第二层基线。最后一次 CI 针对该基线上的实际发布头。复核的改动涵盖真实 CLI、包矩阵、文档、治理及共享证据。
