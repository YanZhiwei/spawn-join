<!-- DELIVERY_CURRENT_OUTCOME_BEGIN -->
## Current delivery outcome

- **delivery_run**: channel-snapshot-base-model-20261202
- **lane**: bugfix
- **status**: delivered
- **outcome**: merged
- **provider**: github
- **repository**: yanzhiwei/spawn-join
- **number**: 117
- **pull_request**: https://github.com/yanzhiwei/spawn-join/pull/117
- **reviewed_head**: c91ed46d0b2db36745af8c619c564c153b9d6772
- **original_pr_head**: 8634c7b9540599bc3510291f7be08b8dd8071e98
- **published_head_proof**: published-evidence-archive
- **base_revision**: 5a08419097cc338f5c24afff98ae7b4d9d417ca5
- **merged_revision**: cd36b1344ce50df8e4cde740dbc9c59c5b8e8c70
- **effective_head**: cd36b1344ce50df8e4cde740dbc9c59c5b8e8c70
- **merged_at**: 2026-12-02T16:41:07Z
- **observed_at**: 2026-12-02T16:42:28.0000000+00:00
- **outcome_recorded_at**: 2026-12-02T16:42:28.0000000+00:00
- **verification_file**: .specify/delivery/channel-snapshot-base-model-20261202/runtime/observed-pr.json
- **merge_proof**: evidence-archive
<!-- DELIVERY_CURRENT_OUTCOME_END -->

## Historical validation snapshots

<!-- Existing validation, review, CI, and limitation content below is retained verbatim as historical evidence. -->

# 渠道快照模型引用冲突修复证据

## 发布前验证快照

- **delivery_run**: channel-snapshot-base-model-20261202
- **lane**: bugfix
- **evidence_path**: .specify/delivery/channel-snapshot-base-model-20261202/evidence.md
- **exploration_path**: .specify/delivery/channel-snapshot-base-model-20261202/exploration.md
- **base_revision**: 5a08419097cc338f5c24afff98ae7b4d9d417ca5
- **merge_base**: 5a08419097cc338f5c24afff98ae7b4d9d417ca5
- **reviewed_head**: c91ed46d0b2db36745af8c619c564c153b9d6772
- **original_pr_head**: pending
- **content_fingerprint**: SHA-256 1ed63a6fe519b998309333409febeb8a7c5213152e7dfc0b2703cbbb13da88e1
- **requirements_fingerprint**: SHA-256 0aab5ec51f7a9a95786a09633ee229311c1fb5a3b61890de6298f25aa3800949
- **method_identity**: builtin，独立上下文，六维审查
- **repository_checks**: not-run；2026-12-03 发布前，通过 GitHub Actions 按 reviewed_head 查询返回零条。仓库的 Quality 工作流在创建 PR 时启动，合并条件为该 PR 的 CI 通过。
- **bug_slug**: channel-snapshot-base-model
- **assessment_path**: .specify/bugs/channel-snapshot-base-model/assessment.md
- **assessment_hash**: SHA-256 bde3ae242cbb990cc08e8ae2ff5e167011f1ac8e9cd80945582fbdb840d0b9b7
- **pull_request**: pending
- **observed_at**: 2026-12-03（Asia/Shanghai）

在模型目录中将 `fast.metadata_ref` 切到新模型，保留快照中指向旧模型的同名渠道，并移除新模型的共享记录。原实现先查共享记录并返回空值，跳过了渠道检查。修复后，读取摘要时会得到带有快照路径、字段及两个模型引用的 `ConfigurationError`。无同名渠道且缺少共享记录时依旧返回 `None`。

| 审查提交中的文件 | Git 模式与 blob | 用途 |
| --- | --- | --- |
| `packages/infra/llm-provider-langchain/src/spawn_join_llm_provider_langchain/model_file/_metadata.py` | 100644 / b3fae2f838172b4f6f05ac94d3f7079b07dc8427 | 在共享记录查找之前检查渠道引用，再进行原有合并 |
| `packages/infra/llm-provider-langchain/tests/test_model_metadata.py` | 100644 / 3d39898f63044ee0983ae3baf56c88164ed3674f | 通过公开目录入口区分冲突及允许缺失，核对完整错误文本 |

| 实际验证 | 环境、结果 |
| --- | --- |
| 修复前三组正式回归用例，pytest 过滤 `channel_base_model_mismatch or missing_channel_and_shared_model` | 包目录、Windows，退出 1；仅共享记录缺失的冲突用例失败，另外 2 项通过 |
| 元数据测试文件与原始三组复现 | 仓库根、适配包虚拟环境，退出 0，36 项通过 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-llm-provider-langchain` | 仓库根、Windows，退出 0，323 项包测试通过。锁检查、格式、lint、严格类型、独立构建、隔离安装、依赖和导入检查均通过 |
| 同步包 `tests/test_runner.py`、`tests/test_model_file.py` | 仓库根、同步包虚拟环境，退出 0，30 项通过 |
| 完整提交范围的 `git diff --check` | 退出 0 |

本地独立审查覆盖需求、代码质量、架构、正确性、安全与兼容、测试有效性。首次审查通过，发现项为零，未进入修复轮次。内容指纹来自该运行的 Review 输入；需求指纹来自对 17 个评估、决策、治理与说明文件的有序路径及 SHA-256 映射。原生审查报告 SHA-256 为 `39efcb4f2df72b57f6b124371fd16fdcf500f6d8b4c328603e43bd739ef7a989`。维护者已批准该提交的最终审查。

## 发布前验证限制

本次行为发生在读取本地目录摘要时，验证使用合成 YAML/JSON，未调用外部模型服务。构建期间 uv 提示根目录无 project 表，部分 Windows 硬链接回退为复制，所有检查正常完成。既有双语包说明已描述不匹配时抛错，ADR-0006、0008 均为 Accepted，ADR-0009 为 Proposed，本次无需调整 ADR。

## 发布与远端验证记录

- **published_head**: 8634c7b9540599bc3510291f7be08b8dd8071e98
- **reviewed_diff_archive**: runtime/published-8634c7b.diff
- **reviewed_diff_archive_sha256**: 13f6717ecb720656d68db6b8de623aa50faeb14c7defcec63efcf309042d02fd
- **reviewed_diff_archive_base**: 5a08419097cc338f5c24afff98ae7b4d9d417ca5
- **reviewed_diff_archive_head**: 8634c7b9540599bc3510291f7be08b8dd8071e98
- **reviewed_diff_archive_reviewed_head**: c91ed46d0b2db36745af8c619c564c153b9d6772

审查通过后，发布分支添加本文件，并补上 PR 门禁识别的验证限制标题。原生 `verify-publication` 确认审查提交到发布提交之间只有该证据文件变化。使用 GitHub 的实际 PR 正文、基线和发布提交运行 `scripts/check-pr-evidence.ps1`，退出码为 0。

GitHub Actions 事件延迟期间，手动触发的 Quality 工作流在该发布提交上完成了 29 项检查。随后 GitHub 为同一提交执行了两轮 PR 事件工作流，每轮 29 项均通过，包含 PR 专属证据检查与 `Quality Gate`。分支保护状态为 `CLEAN` 后执行 squash 合并，发布提交与合并提交的完整 Git 树相同。[手动运行](https://github.com/YanZhiwei/spawn-join/actions/runs/46925375533) · [第一次 PR 运行](https://github.com/YanZhiwei/spawn-join/actions/runs/46926529124) · [第二次 PR 运行](https://github.com/YanZhiwei/spawn-join/actions/runs/46927183017) · [修复 PR #117](https://github.com/YanZhiwei/spawn-join/pull/117)
