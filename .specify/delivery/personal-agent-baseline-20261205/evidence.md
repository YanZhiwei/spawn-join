delivery_run: personal-agent-baseline-20261205
lane: feature
evidence_path: .specify/delivery/personal-agent-baseline-20261205/evidence.md
base_revision: 4511dc325c1652a57b6bdb188dc8be746465e477
reviewed_head: 6caf32e319a718d601acc6b5a178df4b359362ec
original_pr_head: pending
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
