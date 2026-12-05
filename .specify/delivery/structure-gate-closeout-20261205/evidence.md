<!-- DELIVERY_CURRENT_OUTCOME_BEGIN -->
## Current delivery outcome

- **delivery_run**: structure-gate-closeout-20261205
- **lane**: lightweight
- **status**: delivered
- **outcome**: merged
- **provider**: github
- **repository**: yanzhiwei/spawn-join
- **number**: 123
- **pull_request**: https://github.com/yanzhiwei/spawn-join/pull/123
- **reviewed_head**: ed994690f772be461a4afbc9ed41cf7fb5c2307b
- **original_pr_head**: ec06882e43b20b5bd7f66581750f17a2d1945db5
- **published_head_proof**: published-evidence-archive
- **base_revision**: 196a8dbbbab5268abf43d7dd76fb18ad7d0cf70a
- **merged_revision**: 3b324b866b1b7d0bee87c384eabebc31666a02dc
- **effective_head**: 3b324b866b1b7d0bee87c384eabebc31666a02dc
- **merged_at**: 2026-12-05T15:13:09Z
- **observed_at**: 2026-12-05T15:13:31.936Z
- **outcome_recorded_at**: 2026-12-05T15:13:31.936Z
- **verification_file**: .specify/delivery/structure-gate-closeout-20261205/runtime/observed-pr.json
- **merge_proof**: evidence-archive
<!-- DELIVERY_CURRENT_OUTCOME_END -->

## Historical validation snapshots

<!-- Existing validation, review, CI, and limitation content below is retained verbatim as historical evidence. -->

# Delivery evidence — structure gate closeout

- **delivery_run**: structure-gate-closeout-20261205
- **lane**: lightweight
- **evidence_path**: .specify/delivery/structure-gate-closeout-20261205/evidence.md
- **status**: active (review approved; publication pending)
- **base_revision**: 196a8dbbbab5268abf43d7dd76fb18ad7d0cf70a
- **reviewed_head**: ed994690f772be461a4afbc9ed41cf7fb5c2307b
- **reviewed_content**: source commit at the reviewed head; 14 changed paths; the evidence file is added in a follow-up commit
- **original_pr_head**: not-yet-published
- **pull_request**: pending
- **content_fingerprint**: sha256:c850c781cdf078275d28389a8f17232c61eb49f58d82b936bc73f1334be084fd
- **requirements_fingerprint**: sha256:a0af91a1f4220e91315639ba37506215e13c0c8ec0cda3d9e67f929025bb7dae
- **method_identity**: builtin reviewer contract; independent fresh-context reviewer; local Python 3.11.9

## Scope

1. Finish the existing repository structure gate: document it, register its
   regression command in the quality profile and Delivery verification config,
   keep the CI wiring, and validate it.
2. Remove the private cross-module `_parse_model_key` import in
   `spawn-join-llm-provider` by renaming it to package-internal
   `parse_model_key`, updating the two metadata call sites, and removing the
   `pyright: ignore[reportPrivateUsage]` suppression. No public API or behavior
   change.

## Changed paths

```text
.github/workflows/quality.yml
.specify/extensions/delivery/delivery-config.yml
.specify/extensions/quality/quality-config.yml
docs/development/quality-gates.md
packages/core/llm-provider/src/spawn_join_llm_provider/metadata/parsing.py
packages/core/llm-provider/src/spawn_join_llm_provider/metadata/types.py
packages/core/spawn-join-core/pyproject.toml
packages/core/spawn-join-core/src/spawn_join_core/__init__.py
packages/core/spawn-join-core/src/spawn_join_core/py.typed
packages/core/spawn-join-core/tests/test_package.py
scripts/check-structure.ps1
scripts/quality.ps1
scripts/structure-contract.json
scripts/test-structure.ps1
```

## Verification

| 检查 | 实际结果 | 证据 |
|---|---|---|
| `pwsh -NoProfile -File scripts/quality.ps1 -Check structure` | exit 0；0 error | `runtime/logs/structure.log` |
| `pwsh -NoProfile -File scripts/test-structure.ps1` | exit 0；9/9 场景 | `runtime/logs/structure-regression.log` |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check docs` | exit 0；227 files / 1064 links | `runtime/logs/docs.log` |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check governance` | exit 0；0 error，1 条既有 warning | `runtime/logs/governance.log` |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check static` | exit 0 | `runtime/logs/static.log` |
| `pwsh -NoProfile -File scripts/test-static.ps1` | exit 0；3 场景 | `runtime/logs/test-static.log` |
| Core Black/isort/Ruff/Pyright/pytest | 全部 exit 0；9 passed | `runtime/logs/core-checks.log` |
| Core wheel/sdist、隔离安装、pip check、isolated import | exit 0 | `runtime/logs/core-build.log` |
| LLM provider Black/isort/Ruff/Pyright/pytest | 全部 exit 0；187 passed | `runtime/logs/llm-provider-checks.log` |
| LLM provider wheel/sdist、隔离安装、pip check、isolated import | exit 0 | `runtime/logs/llm-provider-build.log` |
| `git diff --check` | exit 0 | `runtime/logs/git-diff-check.log` |

独立 Review：`REVIEW_VERDICT: pass`，六个维度全部 pass，coverage complete，
无 finding，`REPAIRABLE: false`。报告见
`runtime/final-review-report.md`，机器回执见 `runtime/result-review.json` 与
`runtime/native-receipt-review-be2de6a67a414b0a9210f98b42ca220a.json`。

Package README 判断：`PACKAGE_README_VERDICT: unchanged`；Core 与 provider 的
README 现有公共 API/根导出说明仍准确，见 `runtime/package-readme-report.md`。

## Review identity

- **base_revision**: 196a8dbbbab5268abf43d7dd76fb18ad7d0cf70a
- **reviewed_head**: ed994690f772be461a4afbc9ed41cf7fb5c2307b
- **reviewed_content**: source commit at the reviewed head; evidence added in a follow-up commit
- **content_fingerprint**: sha256:c850c781cdf078275d28389a8f17232c61eb49f58d82b936bc73f1334be084fd
- **requirements_fingerprint**: sha256:a0af91a1f4220e91315639ba37506215e13c0c8ec0cda3d9e67f929025bb7dae
- **native_review_report**: runtime/final-review-report.md
- **native_review_receipt**: runtime/native-receipt-review-be2de6a67a414b0a9210f98b42ca220a.json
- **publication_head**: pending; no commit, push, or PR has been created

## Limitations / 限制

- `scripts/test-quality.ps1` exits 1 on this host because Application Control
  blocks spawning the installed `black` console script (os error 4551).
  Equivalent locked-version checks were executed as Python modules and passed;
  see `runtime/quality-accepted-limitations.md`.
- `scripts/test-governance.ps1` exits 1 in the pre-existing `a heading in a code
  block is not a document anchor` scenario. The same failure reproduces from a
  clean `git archive HEAD` checkout at `196a8db`; the actual governance check
  passes.
- The maintainer accepted both limitations in this session (`A`). They are not
  counted as passing checks.
- Local verification used Python 3.11.9. Python 3.14 is covered by the project
  CI matrix but was not executed locally for this change.
- The source commit is `ed994690f772be461a4afbc9ed41cf7fb5c2307b`; this evidence
  file is added in a follow-up commit so PR CI can compare the reviewed source
  tree. Push and PR creation are authorized separately; remote CI is still pending.

## Changed-path review summary

- The structure gate owns repository structure and dependency-direction rules;
  `quality.ps1` and CI only invoke it.
- The quality/delivery config now register the structure check and its
  regression command.
- Core gains explicit `__all__`, `py.typed`, and wheel package-data coverage.
- The provider rename keeps validation behavior, messages, and public exports
  unchanged.

## Rollback

Revert the 14 paths above. No persistent data, migration, release, or
public-contract change is involved.

## Close publication proof

- **published_head**: ec06882e43b20b5bd7f66581750f17a2d1945db5
- **reviewed_diff_archive**: runtime/published-head.diff
- **reviewed_diff_archive_sha256**: 852a31b044a5b0ef1fb3a7cb2b2a68321afb7e7dd142fac105631c3c9cb26ec3
- **reviewed_diff_archive_base**: 196a8dbbbab5268abf43d7dd76fb18ad7d0cf70a
- **reviewed_diff_archive_head**: ec06882e43b20b5bd7f66581750f17a2d1945db5
- **reviewed_diff_archive_reviewed_head**: ed994690f772be461a4afbc9ed41cf7fb5c2307b
