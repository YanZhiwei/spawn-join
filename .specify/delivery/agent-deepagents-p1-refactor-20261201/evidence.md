# P1 重构交付证据

- **delivery_run**: agent-deepagents-p1-refactor-20261201
- **lane**: lightweight
- **evidence_path**: .specify/delivery/agent-deepagents-p1-refactor-20261201/evidence.md
- **base_revision**: e5959d754a7f61158c77cce720bf560b5ce31f04
- **reviewed_head**: bb8043cc921275059ca4f5c10da3d268ebfa2cf2
- **original_pr_head**: not-yet-published
- **content_fingerprint**: sha256:71120b4b675a4e5c9d2dfd0bcab6a367a99be6ae95177823ebc6d84cca312466（方法：14 个包内变更路径排序 + 路径字节 + 逐文件 SHA-256，header `lightweight-content-v1`，按 commit `bb8043c` 的 blob 字节；评审工作区原始字节为 `sha256:3920f8c95bcec30efca0a56b2731a1dc7279df8c4134de7a8303a0dd4c268ce0`，两者在 CRLF→LF 归一后逐文件一致）
- **requirements_fingerprint**: sha256:946f5afef3a7b5798bc6219725e60579c655f8fe5145713fdccd35fd88dfd1a4（方法：AGENTS.md、constitution.md、package-boundaries.md、ADR-0010/0014/0017 逐文件 SHA-256 排序聚合，header `lightweight-requirements-v1`；有界请求身份 = `ca542ecf07e6a2edecb22dc45c0786564742a8922039f96d4ec50a50eb7ad41f`）
- **method_identity**: builtin reviewer contract `.specify/extensions/review/templates/reviewer.md` sha256 `fa3b87b0989adaa20b24b21674261589be82f7736a6ed2d7115d5ca566f4f030`；无外部 method adapter
- **repository_checks**: pending — 源码提交 `bb8043c` 已创建，PR/远端 CI 尚未发布；发布后在本记录追加实际 check 名称与结论
- **pull_request**: pending

## 历史验证快照

- **observed_at**: 2026-12-01T15:55:00+00:00
- **lane / scope**: lightweight / outgoing-diff
- **base / reviewed content**: `e5959d754a7f61158c77cce720bf560b5ce31f04` → source commit `bb8043cc921275059ca4f5c10da3d268ebfa2cf2`
- **review gate**: 用户于 2026-12-01 回复 **“批准”**；Review 结果为 pass，无未解决 blocker
- **changed paths**: `supervisor.py`、`_assembly_plan.py`、`_reporting.py`、`tests/support.py`、`tests/__init__.py`、9 个测试文件（共 14 个包内路径）
- **README-affecting surface**: 无（内部私有模块与测试辅助；公共 API、依赖、错误行为、测试命令未变）
- **commit identity**: 源码提交 `bb8043c` 是 Review 所消费工作区内容的逐字节提交（CRLF→LF 归一后一致）；Evidence 以 evidence-only 提交追加，`reviewed_head` 保持源码提交不变

## 验证结果

| 检查 | 工作目录 | 命令 | 退出码 / 结果 |
|---|---|---|---|
| 基线测试 | 仓库根 | `uv run --locked --no-sync --directory packages/infra/agent-deepagents pytest -c <repo-root>/pyproject.toml <repo-root>/packages/infra/agent-deepagents/tests -q` | 0 / `316 passed` |
| 包级质量门（工作区） | 仓库根 | `pwsh -NoProfile -File scripts/quality.ps1 -Package spawn-join-agent-deepagents` | 0 / `Quality checks passed for the requested scope.` |
| 包级质量门（提交 `bb8043c`） | 仓库根 | 同上 | 0 / `Quality checks passed for the requested scope.` |
| 最终完整测试（质量门内） | 仓库根 | 同上（质量门执行 pytest） | 0 / `316 passed` |
| 空白/差异检查 | 仓库根 | `git diff --check` | 0 / 无空白错误 |
| Standards | 仓库根 | 语义审查，报告见 `standards-report-commit.md` | `STANDARDS_VERDICT: pass` |
| 独立 Review | 仓库根 | fresh-context reviewer，报告见 `reviews/outgoing-diff/review-commit.yml` | `REVIEW_VERDICT: pass` |
| Simplify | 仓库根 | 只读扫描，报告见 `simplifications.md` | `SIMPLIFY_SCAN: none` |
| Package README | 仓库根 | 内部变更判定，报告见 `package-readme-report.md` | `PACKAGE_README_VERDICT: pass`（unchanged） |

质量门覆盖：`uv lock --check`、`uv sync --locked --extra mcp`、Black、isort、Ruff、
Pyright strict、pytest、wheel/sdist 构建、隔离安装、`pip check`、基础/extra 隔离导入和
MCP wheel 调用探针。提交 `bb8043c` 上的原始输出保存在 `runtime/quality-run-commit.log`。

## Review 发现

- `RV-1`：minor / dismissed。`plan_rubric` 在模型解析前构造 `RubricMiddleware`，旧实现是在解析后；
  已核查构造器无副作用、不改变异常/图/报告。保留为未来 DeepAgents 升级时的顺序复核点，不构成 blocker。

## 限制

- 当前源码提交 `bb8043c` 已创建，但尚未推送、未创建 PR；远端 CI 为 `pending`。本地质量门通过不等同于远端 CI 通过。
- 提交 blob 与工作区的差异仅为 Git 的 CRLF/LF 归一；逐文件校验后 14 个路径内容一致。
- 未运行 `spawn-join-personal-assistant` 应用包测试；该包仅通过顶层公共 API 使用本包，公共 API 未变。
- 本机 `isort` wheel 的编译扩展在 Python 3.11 下加载失败，使用同版本 `.py` 回退模块完成检查；
  这是本机环境问题，未修改仓库源码、锁文件或质量配置。

## 证据文件

- `quality-report-commit.md` — sha256 `ae3a2136bd28df0a965cbace656d7136bb089e53b7e646b4e78989f1d6eaf45e`
- `standards-report-commit.md` — sha256 `209343e56e35563242efc1b8c45ca81f184f8524359b35667f7c808fd48f7f15`
- `reviews/outgoing-diff/review-commit.yml` — sha256 `a7a36174a039a4e791d3578fdad2c15f3b9a40ac759adeb3496bf8fa400f97d9`
- `package-readme-report.md` — sha256 `3fea4cea5c929301c0f53d773c744e9a6b08dbb884b99f5a60bb1d667b0825a9`
- `simplifications.md` — sha256 `15499c7c80b9b8019dd9a784cc61bb0a8af4bd6bc3054c441a192fb119baf8bd`
- `runtime/quality-run-commit.log` — sha256 `99f9cbd5a0d063455a2ccca120b314a8a56c909d0c1a70443f29ddb187aa809e`
