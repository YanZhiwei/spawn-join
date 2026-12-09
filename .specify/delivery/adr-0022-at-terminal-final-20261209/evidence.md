<!-- DELIVERY_CURRENT_OUTCOME_BEGIN -->
## Current delivery outcome

- **delivery_run**: adr-0022-at-terminal-final-20261209
- **lane**: bugfix
- **status**: delivered
- **outcome**: merged
- **provider**: github
- **repository**: yanzhiwei/spawn-join
- **number**: 135
- **pull_request**: https://github.com/yanzhiwei/spawn-join/pull/135
- **reviewed_head**: 3aa98d8f7497c4feafb31ad83045086a456b2869
- **original_pr_head**: fefb231b611939fed6e85ffee8c0d39f5fb335b9
- **published_head_proof**: published-evidence-archive
- **base_revision**: 6e625edea4f7ad96c18b89f6e1420ae9c6895a48
- **merged_revision**: bbbd45b0a19cb07e1669a691550a44a112589023
- **effective_head**: bbbd45b0a19cb07e1669a691550a44a112589023
- **merged_at**: 2026-12-09T13:05:31Z
- **observed_at**: 2026-12-09T13:07:29+00:00
- **outcome_recorded_at**: 2026-12-09T13:07:29+00:00
- **verification_file**: .specify/delivery/adr-0022-at-terminal-final-20261209/runtime/observed-pr.json
- **merge_proof**: evidence-archive
<!-- DELIVERY_CURRENT_OUTCOME_END -->

## Historical validation snapshots

<!-- Existing validation, review, CI, and limitation content below is retained verbatim as historical evidence. -->

# ADR-0022 一次性调度修复的 Bugfix Evidence

## 发布验证快照

- **delivery_run**: adr-0022-at-terminal-final-20261209
- **lane**: bugfix
- **observed_at**: 2026-12-09T20:52:47+08:00
- **evidence_path**: .specify/delivery/adr-0022-at-terminal-final-20261209/evidence.md
- **exploration_path**: .specify/delivery/adr-0022-at-terminal-final-20261209/evidence.md#复现与评估
- **bug_slug**: adr-0022-at-terminal
- **assessment_path**: .specify/bugs/adr-0022-at-terminal/assessment.md
- **assessment_hash**: sha256:bbb4d57d1cb3a5f09a4d699d2f49050e8530de3a1a5d68879458c1727161bda3
- **base_revision**: 6e625edea4f7ad96c18b89f6e1420ae9c6895a48
- **reviewed_head**: 3aa98d8f7497c4feafb31ad83045086a456b2869
- **original_pr_head**: pending
- **content_fingerprint**: sha256:2b91f0c0bc97e0591049bf9d3e24d70a99a6a21c02d67abb9ebf2a7e7de1253c (SD runtime snapshot)
- **requirements_fingerprint**: sha256:c0b765e3868b8cfca92b2bde9758780e1a41951b87fdaac0b40b0de6d1fdd3d6 (按路径排序的文件 SHA-256 映射)
- **method_identity**: builtin Reviewer contract, independent Codex read-only review
- **repository_checks**: not-run (本地审查快照，GitHub Actions 结果以草稿 PR 的 Checks 为准)
- **pull_request**: pending
- **adr_0022_review**: pass
- **adr_0022_reviewed_head**: 3aa98d8f7497c4feafb31ad83045086a456b2869

## 复现与评估

修复前创建到期的 `at` 计划并运行一次调度。工作项只到入队状态时，计划已经停用。要求入队后保持启用的成功与失败两条回归在修复前均失败。审批续跑抛出 `LLMCallError` 时，工作项原先停在 `running`。等待审批时的手动暂停与恢复也曾误报一次性计划已完成。

现在一次性计划入队后清空派发游标，使用原幂等键识别已经派发的工作项。等待中可撤销暂停，成功或失败后将结果与停用状态写入同一次计划库事务。进程在工作库写入终态后中断时，后续 tick 或恢复命令可补写结果。保持旧版已停用记录的原状态，恢复命令会先核对原工作项。`every` 和 `cron` 恢复仍只需要计划库，循环计划结果写回保留数据库中较新的暂停和游标。计划在终态回写前被另一连接删除时，工作项仍正常收口。两种交错均有修复前失败、修复后通过的双连接回归。数据库结构、依赖和工作队列公共接口保持原样。

本节保留 Bugfix 的复现、判断和验收。上面的 assessment 路径与摘要标明本地审查输入，复验可直接使用本节和随 PR 发布的代码测试。 [ADR-0022](../../../docs/decisions/agent/0022-personal-agent-recurring-schedules.md)

## 最终 SD Review

独立 Reviewer 核对了提交 `3aa98d8f7497c4feafb31ad83045086a456b2869`。复审沿用同一 Bugfix Run。发布前核对了循环计划的暂停状态保留和已删除计划的回写兼容性。最终提交刷新了核对回执，复用的已审文件均已验证 Git 对象一致。本节使用新提交的新回执。SD 协调器在同一输入快照接受 Quality、Standards 和 Reviewer 回执，最终 `require --kind review` 退出码为 0。

| 项目 | 结果 |
| --- | --- |
| `REVIEW_VERDICT` | `pass`，独立审查，覆盖完整 |
| 六维结论 | requirements、code_quality、architecture、correctness、security_compatibility、test_effectiveness 均为 `pass` |
| `adr_review` | ADR-0022 `pass`，本轮 ticket `f7a6599f43ec4bcb99b150b9fcfe738c`，target 和 merge base 均为 `6e625edea4f7ad96c18b89f6e1420ae9c6895a48` |
| 原生报告 SHA-256 | `fadfd44e7f3051a9cf7ce60f4da95ad153635db3406bf8d5f1d5cf7e956a6662` |
| 原生回执 SHA-256 | `ab1c1ea808393601d35c728efc1734634906031520bb95cae5283eb9d1cb704f` |
| 本地 SD 协调器候选脚本 SHA-256 | `9bdf55e878a2dc0c0acbe819eb758ac7c2541eb5c33bfb6c38eecfd4f486bd01` |

| 发现 | 复审确认 |
| --- | --- |
| `ADR0022-01` | 暂停且游标尚未推进的已派发计划按原幂等键补写终态。 |
| `ADR0022-02` | 仅改审批状态转换也触发 ADR 核对，目标分支相关变化会阻止过期 Close。 |
| `ADR0022-03` | 审批续跑异常使原工作项落为失败，计划停用，下一轮不再执行该项。 |
| `ADR0022-04` | 等待审批时可恢复手动暂停。已记录终态和等待补写的终态均拒绝恢复。 |
| `ADR0022-05` | Close 核对原合并相对第一父提交确实发布了同一 Run 的 Evidence。 |
| `ADR0022-06` | 工作库无法打开时，`every` 和 `cron` 仍可恢复。 |
| `ADR0022-07` | 循环计划结果写回保留另一连接已提交的暂停和游标，暂停后不会再次派发。 |
| `ADR0022-08` | 终态写入与删除交错时，已完成的工作项仍正常收口。严格写回接口在计划不存在时仍给出错误。 |
| `ADR0022-09` | 调用前已删除的计划仍跳过可选写回，保持原有缺行语义。 |

## Quality Gate

以下检查在独立干净检出 `3aa98d8f7497c4feafb31ad83045086a456b2869` 上实际执行。使用 Python 3.12 和包锁文件，仓库根目录未带入旧 Run 的临时记录或 Spec。

| 检查 | 结果 |
| --- | --- |
| `scripts/quality.ps1 -Package spawn-join-personal-agent` | 退出码 0，290 通过、10 跳过。格式、lint、严格类型、wheel 安装和 MCP 调用探针通过。 |
| 调度、审批和重启专项 pytest | 退出码 0，61 通过。项目的 JUnit 闸门验证一次性成功、失败和循环调度的必需测试实际执行。 |
| `scripts/test-pr-evidence.ps1` | 退出码 0，67 个场景通过。 |
| `scripts/quality.ps1 -Check docs`、`governance`、`structure`、`static` | 均为退出码 0。治理保留历史 Evidence 新鲜度提示。 |

## 从 Git 复验

准备 Git、PowerShell 7、uv、Python 3.12 和 Node.js 22 或更新版本。以下命令从 GitHub 检出草稿 PR 分支，然后在仓库根目录运行。`reviewed_head` 是受审查的代码提交，发布提交另外增加本文件。复验只用 Git 中的内容和重新安装的包依赖。

```powershell
git clone --branch codex/adr-0022-at-terminal https://github.com/YanZhiwei/spawn-join.git spawn-join-adr-0022
Set-Location spawn-join-adr-0022
$base = '6e625edea4f7ad96c18b89f6e1420ae9c6895a48'
$reviewed = '3aa98d8f7497c4feafb31ad83045086a456b2869'
$published = (git rev-parse HEAD).Trim()

py -3 .specify/extensions/delivery/scripts/delivery_runtime.py verify-publication --run 'adr-0022-at-terminal-final-20261209' --lane bugfix --base $base --head $published --reviewed-head $reviewed
git diff --name-only $reviewed $published

$env:UV_PYTHON = '3.12'
pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-personal-agent
pwsh -NoProfile -File scripts/test-pr-evidence.ps1
foreach ($check in 'docs', 'governance', 'structure', 'static') {
    pwsh -NoProfile -File scripts/quality.ps1 -Check $check
    if ($LASTEXITCODE -ne 0) { throw "Quality check failed ($check)" }
}
```

在草稿 PR 已创建后，可读取 GitHub 的实际 PR 元数据再复跑发布检查。事件文件从当前 PR 重建。

```powershell
$number = gh pr view codex/adr-0022-at-terminal --repo YanZhiwei/spawn-join --json number --jq .number
if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve the draft PR' }
$pr = gh api "repos/YanZhiwei/spawn-join/pulls/$number" | ConvertFrom-Json -AsHashtable
if ($LASTEXITCODE -ne 0) { throw 'Cannot read the draft PR' }
$eventFile = [IO.Path]::GetTempFileName()
try {
    @{ action = 'edited'; repository = @{ full_name = 'YanZhiwei/spawn-join' }; pull_request = $pr } |
        ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $eventFile -Encoding utf8
    pwsh -NoProfile -File scripts/check-pr-evidence.ps1 -EventPath $eventFile
    if ($LASTEXITCODE -ne 0) { throw 'PR Evidence check failed' }
} finally {
    Remove-Item -LiteralPath $eventFile
}
```

只复跑本次专项时，在仓库根目录执行下列命令。预期 61 项通过。

```powershell
uv run --locked --python 3.12 --extra mcp --directory packages/apps/personal-agent python -m pytest -q tests/test_schedule.py tests/test_schedule_store.py::test_recurring_result_keeps_pause_and_cursor_from_another_connection tests/test_schedule_store.py::test_terminal_result_tolerates_plan_removed_before_write tests/test_scheduler.py tests/test_e2e_offline.py tests/test_cli.py::test_at_plan_disables_when_approval_resume_fails tests/test_cli.py::test_schedule_resume_reconciles_at_terminal_writeback tests/test_cli.py::test_recurring_schedule_resume_does_not_open_work_store
```

发布身份校验使用仓库自带的 `verify-publication`。本地 Review 使用验证过的候选协调器。重新独立审查时，可使用仓库安装的 Review 契约，核对两端实际 Git 差异、[ADR-0022](../../../docs/decisions/agent/0022-personal-agent-recurring-schedules.md)、新一轮 Quality 和上述测试断言。重点检查入队、等待时去重、终态停用、审批异常及跨库中断。独立审查需要生成新回执，前一轮哈希用于核对历史身份。

## 限制与未验证项

本地快照覆盖 Windows 离线用例、构建及发布证据校验。发布验证过程中，较早一次专项测试遇到 Windows 替换测试内存文件时的访问拒绝，使用同一提交与命令重跑通过，最终提交也重新执行了专项。GitHub Actions、生产运行和合并属于发布后的观察。Spec 策略为 ephemeral。原生运行文件留在本机，本页保留复验所需的提交、判定、身份和命令。

## GitHub 发布与合并核验

- **published_head**: fefb231b611939fed6e85ffee8c0d39f5fb335b9
- **reviewed_diff_archive**: runtime/published.diff
- **reviewed_diff_archive_sha256**: 81856d95ff7f2e8b9ad33679a989ed9eb7600a20e87ae66ba2bc5c67af3d2f4a
- **reviewed_diff_archive_base**: 6e625edea4f7ad96c18b89f6e1420ae9c6895a48
- **reviewed_diff_archive_head**: fefb231b611939fed6e85ffee8c0d39f5fb335b9
- **reviewed_diff_archive_reviewed_head**: 3aa98d8f7497c4feafb31ad83045086a456b2869

[原 PR #135](https://github.com/YanZhiwei/spawn-join/pull/135) 的发布提交在 [GitHub Quality](https://github.com/YanZhiwei/spawn-join/actions/runs/48306615192) 的 29 项检查中全部通过。
本轮重新执行了原生发布校验。受审提交到发布提交只变更同一 Run 的 Evidence，
发布提交与 GitHub 报告的 squash 合并提交具有相同的 Git 文件树。

二进制差异由 Git 对象即时生成，归档与追踪器观测保留在本地 runtime。
从 main 的干净检出复核时，可用 GitHub 的 PR 引用找回历史发布提交并重建归档。

```powershell
git fetch --no-tags origin refs/pull/135/head
$base = '6e625edea4f7ad96c18b89f6e1420ae9c6895a48'
$published = 'fefb231b611939fed6e85ffee8c0d39f5fb335b9'
$reviewed = '3aa98d8f7497c4feafb31ad83045086a456b2869'
$merged = 'bbbd45b0a19cb07e1669a691550a44a112589023'
if ((git rev-parse FETCH_HEAD).Trim() -ne $published) { throw 'PR head changed' }
py -3 .specify/extensions/delivery/scripts/delivery_runtime.py verify-publication --run 'adr-0022-at-terminal-final-20261209' --lane bugfix --base $base --head $published --reviewed-head $reviewed
if ($LASTEXITCODE -ne 0) { throw 'Publication verification failed' }
git diff --exit-code $published $merged --
if ($LASTEXITCODE -ne 0) { throw 'Merged tree differs from published tree' }
$archive = [IO.Path]::GetTempFileName()
try {
    git diff --no-ext-diff --no-renames --binary --full-index "--output=$archive" $base $published --
    if ($LASTEXITCODE -ne 0) { throw 'Could not reconstruct the publication patch' }
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash -ine '81856d95ff7f2e8b9ad33679a989ed9eb7600a20e87ae66ba2bc5c67af3d2f4a') { throw 'Publication patch digest changed' }
} finally {
    Remove-Item -LiteralPath $archive
}
```
