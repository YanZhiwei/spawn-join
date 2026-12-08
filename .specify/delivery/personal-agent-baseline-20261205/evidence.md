<!-- DELIVERY_CURRENT_OUTCOME_BEGIN -->
## Current delivery outcome

- **delivery_run**: personal-agent-baseline-20261205
- **lane**: feature
- **status**: delivered
- **outcome**: merged
- **provider**: github
- **repository**: yanzhiwei/spawn-join
- **number**: 131
- **pull_request**: https://github.com/yanzhiwei/spawn-join/pull/131
- **reviewed_head**: 6caf32e319a718d601acc6b5a178df4b359362ec
- **original_pr_head**: a78b654ce45fec73c0dc7bbd61877067d9b4dcb6
- **published_head_proof**: published-evidence-archive
- **base_revision**: 3238888ec0561b91eb45e033e35c6699b45c3dd7
- **merged_revision**: 634f03b1b9178e6b73c2169b3f9538c6e4f5e95a
- **effective_head**: 634f03b1b9178e6b73c2169b3f9538c6e4f5e95a
- **merged_at**: 2026-12-07T17:22:35Z
- **observed_at**: 2026-12-07T17:25:28.119928Z
- **outcome_recorded_at**: 2026-12-07T17:25:28.119928Z
- **verification_file**: .specify/delivery/personal-agent-baseline-20261205/runtime/observed-pr.json
- **merge_proof**: evidence-archive
<!-- DELIVERY_CURRENT_OUTCOME_END -->

## Historical validation snapshots

<!-- Existing validation, review, CI, and limitation content below is retained verbatim as historical evidence. -->

delivery_run: personal-agent-baseline-20261205
lane: feature
evidence_path: .specify/delivery/personal-agent-baseline-20261205/evidence.md
base_revision: 4511dc325c1652a57b6bdb188dc8be746465e477
reviewed_head: 6caf32e319a718d601acc6b5a178df4b359362ec
original_pr_head: a78b654ce45fec73c0dc7bbd61877067d9b4dcb6
published_head: a78b654ce45fec73c0dc7bbd61877067d9b4dcb6
reviewed_diff_archive: .specify/delivery/personal-agent-baseline-20261205/runtime/published-diff.patch
reviewed_diff_archive_sha256: 5990b6754ae8e7f461c057b5c2e9d11776b3d863b669552a2e7bedfaaca8686b
reviewed_diff_archive_base: 3238888ec0561b91eb45e033e35c6699b45c3dd7
reviewed_diff_archive_head: a78b654ce45fec73c0dc7bbd61877067d9b4dcb6
reviewed_diff_archive_reviewed_head: 6caf32e319a718d601acc6b5a178df4b359362ec
content_fingerprint: aba9de71843012849a0ec83b4afc20a319c8d75cbe59988f917915dc79426c3e
requirements_fingerprint: 4f5a7581e5f1e1504cd2b09c4795d7302c1123522b97160ede9a3e93c9ac8c34
method_identity: delivery-native-review-v1 + independent-subagent
pull_request: pending
exploration_path: .specify/delivery/personal-agent-baseline-20261205/exploration.md
pr_body_path: .specify/delivery/personal-agent-baseline-20261205/pull-request-S7.md

# Personal Agent MVP — delivery evidence

## Summary

Delivered the Personal Agent MVP as seven independently reviewed layers: the CLI host with
chat and inline approvals, per-workspace memory and skills, optional MCP tools, recurring
schedules, default approval/security policy, report/observability, and bilingual documentation
with the `[mcp]` quality probe. The work is scoped to a single local host/data root; it excludes
Web UI, IM channels, RAG, MCP server mode, containers, Postgres, and multi-tenancy. It does not
store full conversation summaries.

## Verification

- Task closure audit: 25/25 tasks committed and reachable.
- Slice receipts S1-S7: all pass; slice-check ready.
- Full app suite at the reviewed head: 284 passed, 1 skipped.
- Package identity tests: 7 passed.
- Installed personal-agent wheel with `[mcp]`: `PERSONAL_WHEEL_MCP_PROBE_OK`.
- Docs/governance with `-FeatureDir specs/021-personal-agent-mvp`: pass, only pre-existing
  harness warnings.
- CI structure repair: `croniter` and `tzlocal` added to the personal-agent structure contract;
  `quality.ps1 -Check structure` reports 0 errors.
- `git diff --check`: clean.
- All three offline examples exit 0; CLI help lists all ten subcommands.

## Review identity

- Base: `4511dc325c1652a57b6bdb188dc8be746465e477`
- Reviewed task head: `e1c0879f490afe9bc1a21093955de2bd7bedd4a1`
- Reviewed source head: `5e0bdd8493f285522ad4b34905dc56a716276181`
- Publication reviewed head: `6caf32e319a718d601acc6b5a178df4b359362ec` (same tree except this evidence file)
- Content fingerprint: `aba9de71843012849a0ec83b4afc20a319c8d75cbe59988f917915dc79426c3e`
- Requirements fingerprint: `4f5a7581e5f1e1504cd2b09c4795d7302c1123522b97160ede9a3e93c9ac8c34`
- Final outgoing Review: pass, six dimensions, complete coverage, independent.
- T023/T024/T025 task reviews: pass; all blocking findings resolved.

## Limitations and unverified paths

- Local application-control policy blocks `.venv` console launchers, so
  `pwsh scripts/quality.ps1 -Package spawn-join-personal-agent` and full
  `scripts/test-quality.ps1` could not complete on this host. The real failure logs are retained;
  CI runs the same gate. The equivalent installed-wheel `[mcp]` probe passed.
- Real Provider conversations and real MCP services were not configured; those paths are
  `unverified`. Offline fake-model and fixture-MCP paths are covered.
- T010: memory context loaded in an active thread does not hot-refresh within that same thread;
  restart/new-session reads validate writes. The offline example verifies the restart path.

## Post-delivery follow-ups

| ID | Disposition | Owner | Destination | Acceptance authority |
| --- | --- | --- | --- | --- |
| OUT-R1 | open, non-blocking | Personal Agent package maintainer | `packages/apps/personal-agent/README.md`, `README.en.md` | package maintainer review |
| OUT-R2 | open, non-blocking | Personal Agent package maintainer | `src/spawn_join_personal_agent/memory.py`, `tests/test_memory.py` | security review by package maintainer |
| OUT-R3 | open, non-blocking | Personal Agent package maintainer | `src/spawn_join_personal_agent/approvals.py`, `tests/test_approvals.py` | package maintainer review |

## Rollback

Revert the seven slice commits / squash commits in reverse order. No destructive migration was
applied; schedules, approvals, memory, and work data are additive and can remain on disk.
