# Spec Kit Delivery：Release 安装与维护

## 当前入口与归属

- 当前 CLI：Specify 1.5.0（本次现场核对；Bundle 最低要求 1.2.3）；默认集成 OpenCode，
  Codex 核心与 Delivery Skills 均已安装。Bug 扩展按 Bundle pin 为 1.0.1，CLI 1.5.0 实际安装 1.0.2。
- OpenCode 使用 `/sd` 快捷入口，完整原生命令 `/speckit.delivery.route`、`/speckit.delivery.doctor` 继续可用。
- 原生命令由 CLI 安装到 `.opencode/commands/`；不要使用本机旧的连字符包装命令或 `$sd` 判断项目状态。
- 当前 Bundle v0.10.1 通过 Delivery manifest 注册 `sd` 别名；`.opencode/commands/sd.md`
  由安装器从 `speckit.delivery.route` 生成，与 `/speckit.delivery.route` 使用同一套路由契约。
  `/sd` 现在由 Bundle 管理，并包含 v0.4.x 起的 runtime/status/resume/checkpoint 控制面、
  v0.5.0 的扩展 Hook 适配、v0.6.0 的只读 stage-review、审批来源与仓库 CI 证据要求、
  v0.8.x–v0.9.0 的 Skill 路由调用、运行指标和公开 Release 验收，以及 v0.10.1 的
  `task_closure_mode` 任务闭环模式；不再维护项目级薄门面或手工复制生命周期 Prompt。
- 已移除本项目 `.agents/skills/sd/`、`.agents/skills/speckit-delivery/` 手工拷贝；
  核心 Spec Kit 技能与 Fireworks 不属于该清理范围。
- 用户级共享技能未删除，避免影响其他项目。项目入口读取本项目安装的命令，不转发到旧全局技能。

组件与原生命令由安装器管理；`*-config.yml` 由项目管理。核心任务技能和模板有测试要求
定制，升级不得强制覆盖。原生通用 Prompt 中的可选测试表述不削弱 Constitution 的风险相关测试要求。

## PR 结果与交付收尾

1. **合并前交证据。** Handoff 在[项目 PR 模板](../../.github/pull_request_template.md)写入本次 `Delivery-Evidence` 和 `Delivery-Stack`。单 PR 或最后一个发布分组将原生 Evidence 生成的 `.specify/delivery/<run>/evidence.md` 随 PR 发布。合并前可保留 `pending`。分层发布在审查前将批准的分支顺序写入同目录的 `publication-branches.txt`，从首层共享。见[门禁与本地复核方法](quality-gates.md#pr-共享证据)。
2. **查 PR。** 在 GitHub 核对目标分支和最终状态。已合并的 PR 有合并提交和时间，仍开放的 PR 保留交接记录，等结果确定后收尾。
3. **收 Delivery。** 用原 `lane` 和 `delivery_run` 执行 `/speckit.delivery.close`。通过 PR 合并时传 `outcome=merged` 和 `pr`，已获授权的直接合并可传 `merged_revision`。PR 未合并就关闭时传 `outcome=closed`、`pr` 和 `reason`。
   核对 `evidence.md` 的 `Current delivery outcome` 中的 PR 链接和合并提交 `merged_revision`（如有）。原始审查版本和验证结果保留为历史快照。
   如果工作被取代，用 `outcome=superseded` 写明 `reason` 和可查的 `superseded_by`。Close 将实际结果写回本地文件。后续用一个回填 PR 发布同一份记录；本次 Review 关联 ADR-0022 的合并按下文同时回填原 ADR。若同时发布其他工作，填写该工作的验收记录。
4. **查 ADR。** 按[决策生命周期](../decisions/README.md#生命周期)核对维护者的明确决定和该 ADR 的采纳条件。采纳时在 ADR 记录批准人、日期和对应证据，并同步决策索引。只有合并或引用记录的提案继续标为 `Proposed`。

例如，桌面优先策略的合并结果可在 [#82 的交付记录](../../.specify/delivery/desktop-first-package-policy-20261121/evidence.md)查到。该 PR 合入的是策略提案；维护者已于 2026-11-26 接受该策略，当前状态见 [ADR-0016](../decisions/engineering/0016-desktop-first-service-ready-packages.md)。

### ADR-0022 Close 回填

在已同步到目标分支的回填分支上运行原生 Close，再从仓库根执行下列命令。`$runId` 是原功能 PR 的 Delivery Run。脚本读取本地 Close 结果，通过 `gh` 复核原 PR，并原地替换 ADR-0022 验证段内的实现块。

```powershell
pwsh -NoProfile -File scripts/update-close-adr.ps1 -Run $runId
```

将原 Run 的 `evidence.md` 和原 ADR-0022 一起放入同一个 `Delivery-Stack: single` 回填 PR。门禁从原 PR 的合并 Git 树读取通过的 ADR 核对，校验合并 SHA、审查身份和目标分支，并检查回填差异。原 PR 合并后若调度相关文件已变化，先复核较新的变更。ADR 的决策、采纳状态、测试链接和修订历史保留在原位置。[PR 检查规则](quality-gates.md#adr-0022-review)

回填 PR 合并即完成原 Run 的发布收尾。重跑更新命令会报告已发布，门禁会拒绝对该 Run 的第二次回填。

[#98 的交付记录](../../.specify/delivery/agent-work-main-integration-20261123/evidence.md)来自原集成工作树，记录了 #93–#98 的最终集成验收。原 Feature 的部分任务回执仍缺失。补录保留当时的审查和验证正文，并用合并后的 GitHub 观测刷新 Close 结果。

**审查提交和发布提交不同怎么办？** 获得提交授权后，先在包含全部实质改动的提交上完成 Quality、Standards 和 Review，再运行 Evidence 和 Handoff。在 Handoff 完成后将该 run 的 `evidence.md` 随最终 PR 发布。这样 CI 可以逐文件核对审查范围。如果审查时改动还在工作区，先在实际提交上刷新审查。

仅追加证据也会产生新的发布 SHA。核对 GitHub 的实际 base 和 head，确认从 `reviewed_head` 到发布头只有该证据文件变化。按[原生 Evidence 契约](../../.specify/extensions/evidence/commands/speckit.evidence.collect.md)在本机追加 `published_head` 和归档绑定。以下命令从仓库根目录运行，`$archive` 为本次 run 的 `runtime/published.diff` 完整路径。

```powershell
git diff --no-ext-diff --no-renames --binary --full-index "--output=$archive" $prBase $prHead --
Get-FileHash -Algorithm SHA256 -LiteralPath $archive
```

记录归档的 run 相对路径 `reviewed_diff_archive`、`reviewed_diff_archive_sha256`、`reviewed_diff_archive_base`、`reviewed_diff_archive_head` 和 `reviewed_diff_archive_reviewed_head`。保留真实 GitHub 观测，按原生 Close 核对归档和 squash 内容。合并后的单独收尾 PR 带上这些绑定和结果。若发布头又变化，重新核对最终版本。

v0.4.10 提供原生 `verify-publication` 命令。核验单个 PR 或最后一个发布分组时，传入实际 PR 的基线提交、源分支提交及已批准的审查提交。命令直接读取 Git 对象，可在没有本地运行记录的干净检出中执行。

```powershell
python .specify/extensions/delivery/scripts/delivery_runtime.py verify-publication --run $runId --lane $lane --base $prBase --head $prHead --reviewed-head $reviewedHead
```

手工堆叠的 PR 如启用了父分支自动删除，先将依赖它的开放 PR 改到批准的目标分支，确认这些 PR 仍开放，再合并父层。Close 按实际时刻比较观测时间与合并时间。结案后，`status` 在后续提交中保留已验证的结果，证据缺失或被改写时返回 `verification-required`。

## 固定版本与实际安装方式

| 组件 | 来源/版本 |
|---|---|
| Delivery、Decision、Ralph、Review、Simplify、Evidence、Quality、Docs Sync、Diagram | `speckit-delivery` Bundle v0.10.1 |
| Bug | Bundle pin `1.0.1`；Specify CLI 1.5.0 实际安装随包补丁 `1.0.2`，Bundle 记录同时保留两者 |
| Feature / Bugfix / Lightweight Workflow | `speckit-delivery` Bundle v0.10.1 |

当前项目使用 **Bundle v0.10.1**，Bundle 记录拥有 10 个扩展和 3 个 Workflow，共 13 个组件。
v0.5.0 于 2026-11-26 安装，但该次变更随 `811f665` 一并提交且未同步本文档；其实际安装内容已由
`bundle list`、组件 registry 和固定 Tag 逐文件核对，本次 v0.7.0 升级一并补齐记录。
v0.1.0 的逐组件安装只作为历史 bootstrap；v0.1.1 修复了 Workflow Catalog 的 requirements
不一致；v0.1.2 增加 Diagram 扩展与 `speckit.delivery.context`；v0.1.3 增加范围取证与有界
修复复审；v0.1.4 修正 Doctor 对共享 Reviewer 模板的路径引用。v0.2.0 增加
`speckit.delivery.slice`、`templates/slices.md`、Feature 的 `slice`/`slice-gate`，以及
`pr_slicing`、Slice 预算、`stack_provider` 和 `merge_policy`。v0.2.1 让
`speckit.delivery.handoff` 把正文写入 `.specify/delivery/<run>/pull-request.md` 或
`pull-request-<slice>.md`，输出 `PR_BODY_PATH` 和 `gh pr create --body-file` 提示。v0.2.2
把 Delivery 随包兜底 PR 模板改为中文；该兜底仅在项目未配置 `pull_request_template` 且没有
自己的 `.github` 模板时使用，已有项目模板不会被自动覆盖。v0.3.0 新增
`speckit.delivery.close`：在 PR 结果确定后记录 `delivered`/`abandoned`/`superseded`；
`evidence.md` 始终是持久记录并绑定 PR 实际发布的已审阅 HEAD，运行工作区（`exploration.md`、
`slices.md`、receipts、verdicts、reviews、渲染后的 PR 正文）与持久证据分离；Doctor 会报告
缺失或矛盾的交付结果。v0.3.1 新增 `speckit.docs-sync.package-readme`：按包的真实清单、公开
导出、CLI、配置、依赖和测试命令创建或刷新包 README，并在三条 Lane workflow 的最后一步代码
变更之后、Review 之前运行；Docs Sync 配置新增 `package_readme`（`auto`/`required`/`off`）
与 `package_roots`。v0.3.2 新增方法适配、Plan/Slice/Evidence 上下文传递、切片 Gate 后的
计划指纹写回和更严格的 Review/README/Evidence 刷新契约。v0.4.1 新增 `sd` alias、便携式
runtime coordinator、`delivery_run` 恢复/检查点与条件式 owner dispatch，并修复无候选
Simplify 扫描使其不再无效刷新 Quality/Standards 回执。v0.4.2 新增逐任务关闭 transport、
任务级 Quality/Standards/Review 凭证、提交树/checkbox 审计、Close outcome 的原子写入，
以及内部 review slice 与远端 publication group 的显式区分。v0.4.3 新增
`delivery_runtime.py owner-result`，从准确的 pending ticket、原生报告和阶段数据生成带证据
哈希的 native receipt/result，并移除 Feature 在 Ralph 前重复调度的全局 Quality Brief。
v0.4.4 补强有界研究、被否定假设与冲突证据、角色阅读交接、Plan 合作/上下文计划和 Review
设计偏差分类；v0.4.5 补强 Handoff、PR 模板、验证缺口、审查身份和可核验的本地 AI Review
/Repair 历史，不新增 runtime 字段或自动调度器；v0.4.6 为 Docs Sync 增加确定性的项目
README 结构守卫、索引式 README 模板和 `project_readme` 等配置，三条 Lane 在 Review 前
要求结构结论，默认 `auto` 只报告不阻断；v0.4.7 新增按需加载的专项审计指导
（设计历史/意图、新人认知、PR 性能、重复缺陷）并强化 Explore 的目标/症状/手段区分、
反证记录，以及 Diagnosis、Review、Simplify 对首选解释和不变量/消费者影响的质疑，不新增
配置字段、第二本账或编排器。这些仍是引导式契约，不是新增机器强制执行的
语义状态引擎。v0.4.9 修复领域子目录 ADR 与已批准配套文档的规划检查点准入，
保留准确路径、Proposed 状态、审批内容哈希与检查点新鲜度约束；不新增配置键或状态 schema。
v0.4.10 增加干净检出中的 `verify-publication`、Handoff 的分组映射核对，以及跨时区的 Close
观测顺序校验。v0.5.0 注册 Specify、Plan、Tasks、Implement、Converge 与 Bug 生命周期的扩展
Hook，新增 8 个无参数 `speckit.delivery.hook-*` 适配命令和 `delivery_runtime.py active`；Hook
只复用原生工件，不创建 ticket、预算或审批。v0.6.0 让 Feature 按 Core 阶段逐段推进并在每个阶段
后做只读阅读复核，新增 `action=stage-review`、`templates/language.md` 工件语言、审批回执的
`source`/`decided_at`/用户原话来源，以及 `reviewed_head` 的仓库 CI 状态要求；Review 的
非阻塞 follow-up 必须写明 durable owner、去向和接受人。v0.7.0 增加引导安装脚本
`bootstrap-sd.ps1`/`.sh`；v0.7.2 增加首次配置复核、非空项目 Core 初始化授权和非交互
Workflow 启动器，并修复 Ralph 授权路径、切片回执、Doctor 模板定位与 Handoff UTF-8
草稿校验。升级沿用项目已有配置，当前 `artifact_policy: ephemeral` 保持不变。

v0.7.3 要求 Explore 在外部调研前记录讨论类型和有证据支持的现有实现，外部参考须关联具体差距。
新能力、新机制及架构或机制变更须比较架构方向。新功能和架构设计讨论进入 Feature 调研，
沿用现有范围审批。

本项目从 v0.7.3 直接升至 v0.9.0。v0.7.4 增加三条 Lane 的 Review 前 `.specify/adr-review.json`
核对入口，并修复 Doctor 的未决决策停止、Proposed ADR 计划基线、逐次修复预算与 Quality
Profile 实执行要求；v0.7.5 在 Quality Brief 增加 `TEST_REUSE`/`ARCHITECTURE_ENTRY` 判定，
并为 Review/Evidence 记录验收追踪状态和 User Story 采纳建议。v0.8.0 增加
`skill_routes`（`implement`/`test`/`simplify`/`observe`）、随包固定的成熟 Skill 资源
（Matt Pocock `tdd`、Superpowers `writing-good-tests`、Sentry `code-simplifier`、
Microsoft Playwright CLI）、Evidence 前的可选 observe，以及最终 Review 的架构与维护性
小结。v0.8.1 增加带摘要绑定的 Run `export`/`import`、稳定的 `metrics` 输出和
`verify-publication` CI 模板，并把验收追踪行改为机器校验。v0.8.2 拒绝证据不支持结论的
Smoke 记录、把导入的 Run/ledger 作为完整目录原子提升，并加入公开 Release 验收。v0.9.0
让 Doctor 分别报告已安装、已配置和可执行就绪，新增 `requirement_test_gate` 和 Run Metrics
的耗时/重复检查/人工介入统计，把 Lightweight 的成熟 Skill Simplify companion 改为按次
启用，并在发布后调度公开 Release 验收。项目未显式配置 `skill_routes`、`method_adapters`
或 `requirement_test_gate`，按上游默认保持 `builtin` 方法、原生 Simplify/observe 与
`required` 的需求测试覆盖门，交付行为不因升级而改变。

本项目从 v0.9.0 升至 v0.10.1。v0.10.1 为 Feature 增加 `task_closure_mode` 的 `batch`
与 `per-task` 两种模式：`batch` 通过 `task-implement` 记录逐任务实现提交，延后到完整
候选上统一执行 outgoing Quality、Standards 和独立 Review，再由 `batch-gate` 生成一次
正式闭环凭证；同时增加实现提交审计与当前候选闭环检查。新项目默认 `batch`；未配置该键
的已有项目继续 `per-task`。本项目未显式配置 `task_closure_mode`，因此保持 `per-task`，
升级后现有完整运行状态记录显示 `task_closure_mode: per-task`。随包新增初始化模板与
Docs Sync 项目文档模板，Close 增加决策状态记录，Reviewer 增加治理可追溯性要求；
项目已有显式配置和核心模板定制保持不变。

发布说明见 [v0.10.1 Release](https://github.com/YanZhiwei/speckit-delivery/releases/tag/v0.10.1)。
安装取舍见 [ADR-0004](../decisions/engineering/0004-release-managed-delivery-installation.md)。
本次升级命令与验证范围见 [v0.10.1 安装记录](../../harness/evidence/delivery-v0101-upgrade.md)。
历史记录见 [v0.9.0 安装记录](../../harness/evidence/delivery-v090-upgrade.md)、
[v0.7.3 安装记录](../../harness/evidence/delivery-v073-upgrade.md)及
[v0.7.2 安装记录](../../harness/evidence/delivery-v072-upgrade.md)；
更早见 [v0.7.0 安装记录](../../harness/evidence/delivery-v070-upgrade.md)、
[v0.4.10 evidence](../../harness/evidence/delivery-v0410-upgrade.md)、
[v0.4.9 evidence](../../harness/evidence/delivery-v049-upgrade.md)（v0.5.0 的安装内容由
v0.7.0 核对补记），双宿主首次登记见 [v0.4.8 evidence](../../harness/evidence/delivery-v048-upgrade.md)；
更早见 [v0.4.7 evidence](../../harness/evidence/delivery-v047-upgrade.md)；
前一版升级见 [v0.4.6 evidence](../../harness/evidence/delivery-v046-upgrade.md)，早期安装见
[历史 evidence](../../harness/evidence/delivery-release-installation.md)。

## Codex 与 OpenCode 双入口

Codex 使用 `$speckit-sd <需求>` 或完整入口 `$speckit-delivery-route <需求>`，
预检使用 `$speckit-delivery-doctor`。这些入口位于 `.agents/skills/`，由 Bundle 的
Extension manifest 生成并在 `.specify/extensions/.registry` 中登记归属；不复制全局
`$sd` 或项目门面。现有核心 Spec Kit Skills 与模板定制保留。

v0.5.0 的未记录安装只保留了 OpenCode 登记，Codex Skills 文件仍在但未随版本刷新。
v0.7.0 升级先用原生安装路径恢复双宿主，再依次选择两宿主以生成各自入口；无需
`init --force`，也不覆盖核心 Skills 和项目模板定制：

```powershell
specify integration install codex
specify integration use codex
specify integration use opencode
```

最后一步恢复本项目原有的 OpenCode 默认集成；两套入口都会保留，v0.10.1 的扩展各登记
39 个入口（含 alias 与 `speckit.delivery.skill`），另外各有 10 个核心入口，共 49 个。
Codex 下一轮会话可发现新增项目 Skills。
`specify workflow run` 的进程调度使用当前默认集成；需要以 Codex CLI 运行时，先执行
`specify integration use codex`，并同步项目拥有的 `delivery-config.yml` 中的
`integration` 字段。Codex CLI 及其认证须在本机可用；本次安装没有执行真实模型 Workflow。

升级后的双宿主状态、受管文件定制提示和保护范围见
[v0.10.1 安装记录](../../harness/evidence/delivery-v0101-upgrade.md)。

v0.4.8 的发布变化主要补齐六宿主的 Windows/Linux 安装生命周期矩阵和 Cursor Workflow
兼容性，并在 SpawnJoin 中补齐 Codex Delivery 注册。后续升级沿用这两套入口，
通过原生 `integration use codex` / `use opencode` 刷新并恢复 OpenCode 默认集成。
v0.5.0 至 v0.10.1 均未改变宿主入口机制；v0.7.0 升级显式补回被 v0.5.0 未记录安装
遗漏的 Codex 登记，v0.7.2、v0.9.0 与 v0.10.1 升级再次刷新并保留两套入口；v0.8.0 新增
`speckit.delivery.skill`，使扩展入口由 38 增至 39。安装探针通过不等于真实宿主模型
交付或 Ralph 全流程通过。

## 首次接入已有项目

从仓库根目录执行。先备份现有配置与定制内容；这些命令用于**尚未安装交付组件**的项目，
已经安装时先检查清单和差异，不机械重跑或添加 `--force`。不要对现有项目执行
`specify init --force`。

```powershell
specify version
specify integration install opencode --script ps
specify integration use opencode

$base = 'https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.10.1/catalogs'
specify extension catalog add "$base/extensions.json" --name speckit-delivery --install-allowed
specify workflow catalog add "$base/workflows.json" --name speckit-delivery
specify bundle catalog add "$base/bundles.json" --id speckit-delivery --policy install-allowed
specify bundle install speckit-delivery --version 0.10.1
```

Bundle 会安装 `bug`、九个 Delivery 扩展（含 Diagram）以及三条 Workflow。Catalog 的安装信任
只授权已审阅的固定来源，不授权发布、云服务访问或外传仓库内容。安装器对已有共享文件和
定制模板的保留提示是预期现象，不用强制重初始化消除。

### 从 v0.1.0 逐组件安装迁移

先备份配置与核心定制，然后使用 `--keep-config` 移除旧组件，再安装当前固定版本的 Bundle：

```powershell
foreach ($extension in @('bug','decision','delivery','docs-sync','evidence','quality','ralph','review','simplify')) {
    specify extension remove $extension --keep-config --force
    if ($LASTEXITCODE -ne 0) { throw "Extension removal failed: $extension" }
}
foreach ($workflow in @('feature-delivery','bugfix-delivery','lightweight-delivery')) {
    specify workflow remove $workflow
    if ($LASTEXITCODE -ne 0) { throw "Workflow removal failed: $workflow" }
}
```

随后删除旧 Catalog、加入 v0.10.1 Catalog，并执行上面的 `bundle install`。迁移后必须检查：
`bundle list --json` 为 0.10.1、13 个组件；项目 `*-config.yml` 哈希不变；核心任务技能和
`tasks-template.md` 不被覆盖；`auto_execute_hooks: false` 保持。

### 从已有 Bundle 升级

已由 Bundle 管理的项目不需要逐个移除组件，使用 Bundle 自身的更新路径。先用
`specify workflow catalog list` 确认旧来源的索引，再更新三类 Catalog：

```powershell
$base = 'https://raw.githubusercontent.com/YanZhiwei/speckit-delivery/v0.10.1/catalogs'
specify extension catalog remove speckit-delivery
specify extension catalog add "$base/extensions.json" --name speckit-delivery --install-allowed
specify workflow catalog remove 0
specify workflow catalog add "$base/workflows.json" --name speckit-delivery
specify bundle catalog remove speckit-delivery
specify bundle catalog add "$base/bundles.json" --id speckit-delivery --policy install-allowed
specify bundle update speckit-delivery
specify integration use codex
specify integration use opencode
```

最后两条命令刷新本项目已安装的 Codex 和 OpenCode 入口，并恢复 OpenCode 为默认宿主。
升级后检查：`bundle list --json` 为 0.10.1、13 个组件；`*-config.yml` 哈希不变；
`auto_execute_hooks: false`；OpenCode 为 48 个点号原生命令（38 个扩展 + 10 个核心），另有由
manifest 生成的 `sd` alias，共 49 个命令文件。`bundle update` 会重新安装三条 Workflow 并
更新包括 Explore、`speckit.delivery.skill` 命令、Skill 资源、初始化模板和 Docs Sync
项目文档模板在内的扩展文件。

v0.1.4 → v0.4.9 的配置差异需要项目明确处理，而不是让安装器代填：v0.2.0 新增
`pr_slicing`、`slice_warn_files`、`slice_warn_lines`、`slice_requires_approval`、
`stack_provider` 和 `merge_policy`；v0.2.1 新增 `install_pull_request_template`；v0.2.2
把随包 PR 模板改为中文；v0.3.0 不新增必填配置字段，但明确 `artifact_policy` 只决定运行
工作区（`exploration.md`、`slices.md`、receipts、verdicts、reviews、渲染后的 PR 正文）的
保留方式，`evidence.md` 始终是持久记录，并由 `speckit.delivery.close` 记录
`delivered`/`abandoned`/`superseded`；v0.3.1 在 Docs Sync 配置新增 `package_readme`
（`auto`/`required`/`off`）与 `package_roots`，本项目当时显式选择 `auto`；v0.3.2 新增方法适配和
更严格的 Plan/Slice/Evidence 上下文与证据刷新契约；v0.4.1 增加 `sd` alias、便携式
runtime coordinator、`delivery_run` 恢复/检查点和条件式 owner dispatch；v0.4.2 增加
逐任务关闭 transport、Close outcome 的 reviewed/original/merged revision 证明和 publication
group 规划；v0.4.3 新增 `delivery_runtime.py owner-result`，集中生成 native receipt/result、
补全运行目录内 evidence 的 SHA-256，并可选择一次调用现有 `record` 校验；Feature Delivery
移除了 Ralph 前重复的全局 Quality Brief，Ralph 的逐任务 Brief 保留。v0.4.4 将有界研究、角色
阅读交接、合作/上下文计划和设计偏差评审纳入既有阶段；v0.4.5 将 Handoff、PR 模板、
审查身份、验证缺口和本地 AI Review/Repair 历史纳入既有交接；v0.4.6 在 Docs Sync 新增
`project_readme`、`readme_paths`、`readme_max_lines`、`readme_sections` 和
`readme_docs_root`，把项目 README 作为索引执行确定性结构守卫，本项目显式选择
`project_readme: auto`。v0.4.6 不新增配置或审批层。v0.4.7 不新增配置字段、runtime 字段或
审批层，只补充专项审计指导和既有 Explore/Diagnosis/Review/Simplify 的指导式契约；Bug 扩展
仍按 Bundle pin `1.0.1` 安装，当前 CLI 1.5.0 随包 `1.0.2` 生效并由安装器记录实际版本。
v0.5.0–v0.7.2 不新增必填配置键或 runtime schema：v0.5.0 的扩展 Hook 列表由安装器写入
`.specify/extensions.yml`，项目保留 `auto_execute_hooks: false`；v0.6.0 的工件语言由
`templates/language.md` 与请求/项目约定解析，不需要配置字段；v0.7.2 的新安装默认
`ephemeral`，升级保留项目已有 `artifact_policy`；审批来源和仓库 CI 状态沿用
既有 runtime 记录。v0.8.0 的 `skill_routes`、v0.8.0/0.9.0 的 `method_adapters` 和 v0.9.0 的
`requirement_test_gate` 都是可选块：缺少 `skill_routes`/route 时按 `provider: builtin`，
缺少 `requirement_test_gate` 时按 `required`。v0.10.1 的 `task_closure_mode` 同样可选：
随包模板对新项目默认 `batch`，缺少该键的已有项目继续 `per-task`，因此本项目升级后仍保持
既有逐任务闭环，不需要安装器代填。项目默认启用 Slice 路径，设置 `pr_slicing: "auto"`：
所有切片为 standalone 或 flagged 时按 stacked 顺序 squash 到 `main`；`stack_provider: manual`、
`use_queue: false`，并因仓库 Ruleset 要求线性历史而把 `final` 设为 `squash`；integration
交付仍需单独策略评审。Handoff 和 GitHub 使用同一份项目 PR 模板。切片决策见
[ADR-0007](../decisions/engineering/0007-default-slice-delivery.md)。

直接 Workflow 现要求唯一、安全的单段 `delivery_run`；Bugfix 另需规范化的 `bug_slug`。
恢复时沿用相同标识和 `.specify/delivery/<delivery_run>/` 本地记录，不通过换 ID 重置修复预算：

```powershell
specify workflow run feature-delivery --input runtime_python="py -3" --input delivery_run=audit-trail-01 --input spec="增加审计轨迹"
specify workflow run bugfix-delivery --input runtime_python="py -3" --input delivery_run=retry-fix-01 --input bug_slug=duplicate-retry --input report="重试重复通知"
specify workflow run lightweight-delivery --input runtime_python="py -3" --input delivery_run=docs-fix-01 --input change="修正文档标题"
```

这些是用法示例，本次升级未运行 Workflow。项目 `max_review_fix_rounds: 2` 保持不变，
低于上游三槽上限；任务关闭需要当前快照的 Quality、Standards 与独立 Review 三门证据。
Feature 在 `tasks.md` 之后增加 Slice 计划与 Slice Gate；`tasks.md` 仍是唯一执行队列，
`slices.md` 只记录可独立评审/合并的边界，不得增删或重排任务。

v0.3.0 起，合并、未合并关闭、被替代的运行分别记为 `delivered`、`abandoned`、`superseded`。
按[收尾步骤](#pr-结果与交付收尾)核对实际结果。`artifact_policy: ephemeral` 只约束运行工作区，`evidence.md` 始终持久。
已合并的 008 运行已按该契约补记 `delivered` 与 `merged_revision`。

v0.3.1 起，三条 Lane workflow 在最后一步代码变更之后、Review 之前运行
`/speckit.docs-sync.package-readme`。已有包 README 不会被自动重写；节点在下次包变更时
按变更面输出 `updated`、`unchanged-with-reason` 或 `gap`。本项目自 2026-11-21 起选择
`required`，受影响包的 README 缺口阻断 Review，不再只报告；判定清单见
[AGENTS §4.4](../../AGENTS.md)。

## 项目配置

- [Delivery](../../.specify/extensions/delivery/delivery-config.yml)：上游字段及项目安全设置。
  `pr_slicing: "auto"` 默认启用 Slice 计划；所有切片为 standalone 或 flagged 时按
  stacked 顺序 squash 到 `main`。`slice_requires_approval: true` 保留 Slice Gate 的快速确认；
  `stack_provider: manual`、`use_queue: false` 不声称本仓库具备原生 Stacked PR
  或 Merge Queue。stacked 使用逐片 squash；`merge_policy.final: squash` 仅用于
  integration rollup，当前未启用。启用 integration 交付前必须重新评审该策略。
  `pull_request_template` 指向项目拥有的 `.github/pull_request_template.md`，
  `install_pull_request_template: false`。Handoff 通过 `PR_BODY_PATH` 和 `--body-file`
  交接；GitHub UI 读取同一文件。v0.4.5–v0.4.9 期间使用随包中文模板的静态副本；
  以后升级时对照上游模板，保留项目的发布声明。
  未显式写入 `code_context` 时按 `auto` 处理；本项目显式设为 `auto`，Feature 在 `plan`
  前、Bugfix 在 `assess` 前可使用本地 `.codegraph/` 生成上下文；没有索引时降级为部分
  结果，不阻塞交付。v0.8.0/v0.9.0 新增的 `skill_routes`、`method_adapters` 与
  `requirement_test_gate` 保持缺省：方法适配和直接 Skill 路由为 `builtin`，需求到测试的
  覆盖门沿用 `required`。v0.10.1 新增的 `task_closure_mode` 未显式写入，已有项目按
  `per-task` 处理。启用成熟 Skill companion 或截图 observe 须另经项目评审，不在
  本次安装中开启。
- [Diagram](../../.specify/extensions/diagram/diagram-config.yml)：默认 `format: mermaid`、
  `renderer: auto`；未安装渲染器时保持 Mermaid，不自动下载或初始化任何工具。
- [Quality](../../.specify/extensions/quality/quality-config.yml)：共享工具配置、九个保留包、自动化、
  治理文档共十二个 Profile。包级 `quality` 命令组合格式、lint、类型、测试和隔离构建；
  根 `pyproject.toml` 单独映射一次全量门禁，不创建根级 uv 环境。
- [Decision](../../.specify/extensions/decision/decision-config.yml)：唯一 ADR 根 `docs/decisions/`。
- [Ralph](../../.specify/extensions/ralph/ralph-config.yml)：Specs 为 ephemeral、单任务串行。
- [Docs Sync](../../.specify/extensions/docs-sync/docs-sync-config.yml)：手工维护权威文档并执行链接检查；
  当前没有生成投影，因此不虚构 generator 或 publication manifest。v0.3.1 引入
  `package_readme`，本项目当时设为 `auto`；自 2026-11-21 起改为 `required`：包 README 在包
  变更时刷新，受影响包的缺口阻断 Review，判定清单见 [AGENTS §4.4](../../AGENTS.md)；
  `package_roots` 留空，由 manifest 检测。v0.4.6 显式设置 `project_readme: auto`：根 README 按索引执行
  结构守卫，缺口报告但不阻断；`readme_paths`、`readme_max_lines`、`readme_sections` 和
  `readme_docs_root` 使用随包默认值。
- [扩展设置](../../.specify/extensions.yml)：`auto_execute_hooks: false`。安装器登记的
  Specify/Plan/Tasks/Implement/Converge 与 Bug 生命周期 Hook 保留在 `hooks` 映射中，
  但不会自动执行；需要时由 Owner 命令显式调用。

Specs 仍只在本地。安装不授权执行 Ralph、创建任务提交、push、merge 或发布。原生 Ralph
需要干净工作区及独立的任务关闭证据；本次安装验证不等于完整交付循环通过。

## 验证与升级

运行环境要求见 [质量门前置条件](quality-gates.md#prerequisites)。各版本的环境、命令和
退出码以对应 evidence 为准。本次升级的发布资产、组件版本、双宿主入口、配置及定制保留、
项目检查和限制见 [v0.10.1 安装记录](../../harness/evidence/delivery-v0101-upgrade.md)。

```powershell
specify integration status
specify extension list
specify workflow list
specify bundle list --json
pwsh -NoProfile -File scripts/quality.ps1
pwsh -NoProfile -File scripts/test-quality.ps1
pwsh -NoProfile -File scripts/test-governance.ps1
pwsh -NoProfile -File scripts/test-static.ps1
git diff --check
```

另外按 `/speckit.delivery.doctor` 的只读契约核对：配置可解析、Bundle/扩展/Workflow 版本
一致、Feature 包含 Slice 命令/模板/Gate 且 Ralph、Review、Handoff 消费 `slices.md`、所有
Workflow 命令在当前宿主可解析、质量命令实际可运行、语义标准有 owner/mechanism。Doctor
还检查 `pr_slicing`/Slice 预算/`merge_policy`、PR 模板配置，以及 Handoff 是否写出真实
`PR_BODY_PATH` 并给出 `gh pr create --body-file` 提示；v0.3.0 起还检查交付运行是否有
`status`/PR 结果、`superseded_by` 是否可解析，以及安装/升级记录是否误放在交付根目录；
v0.3.1 起还要求 Docs Sync 可用，并校验 `package-readme` 命令、模板和 Review 前的位置；
v0.3.2 继续传递方法、设计和证据上下文；v0.4.1 增加 runtime 状态/恢复/检查点契约，并让
Review 前 Quality/Standards 刷新按运行时 `needs` 条件复用当前回执。无候选 Simplify 扫描
不再被当作规范输入；v0.4.2 增加逐任务关闭、Close outcome 和 publication group 的运行时
校验；v0.4.3 增加 `owner-result` 传输封装，并移除 Feature 的重复全局 Quality Brief；
v0.4.4 补强研究收敛、角色交接、合作计划和设计偏差契约；v0.4.5 补强 Handoff、
PR 模板、审查身份、验证缺口和本地 AI Review/Repair 历史；v0.4.6 校验项目 README
的索引结构、目录一致性和验证缺口；v0.4.7 校验共享专项审计资源与 Simplify 命令资源，
并在 Explore/Review/Simplify 契约中要求反证和不变量/消费者影响；v0.5.0 校验扩展 Hook
注册与声明命令一致，并比较 Catalog Hook 数与 manifest；v0.6.0 校验工件语言契约、三道
正式 Gate、Feature 阶段复核接线及审批来源；v0.7.0 的引导安装脚本和 v0.7.2 的非交互
Workflow 启动器不改变项目内 Doctor 契约；v0.8.0–v0.9.0 的 Skill 路由资源、运行
export/import 与 `metrics`、`verify-publication` 和 `requirement_test_gate` 沿用既有校验
入口，不新增项目级 runtime 字段；v0.10.1 的 `task_closure_mode` 与实现提交审计沿用
既有交付和校验入口。
Doctor 是 Agent Prompt，不是 PATH 可执行文件。安装器生成的命令由
OpenCode 自动重载；旧技能的当前会话缓存不代表新入口缺失。
当前项目保留 48 个点号原生命令（38 个扩展命令 + 10 个核心命令），另有 1 个由 Bundle
manifest 管理的 `/sd` alias；Codex 侧对应 49 个 `speckit-*` Skills，另保留项目固定的
`fireworks-tech-graph`。

升级后应确认生成的 Doctor 指向
[Review 扩展模板](../../.specify/extensions/review/templates/reviewer.md)，而不是
`.specify/extensions/delivery/templates/reviewer.md`。v0.1.3 曾把该共享模板误指向
Delivery 扩展，产生错误的就绪阻塞；v0.1.4 已在上游修复，此后各版本（含 v0.10.1）保持该路径。安装包仍
保持发布原样，不创建重复模板或手工篡改生成命令。若仍看到旧路径，说明安装未真正刷新到
当前版本。

升级前先在临时项目验证新 Release 和 Bundle，检查组件差异、项目配置与定制保留；经确认
后才更新固定 Catalog/Tag，并使用 Bundle 升级或 `--keep-config` 迁移方式。不要编辑生成命令、
安装器 manifest 或 Bundle record 来掩盖漂移。
`.specify/extensions/.cache/`、`.specify/workflows/.cache/`、`.backup/` 与锁文件不提交；
前两类缓存目录与 `.workflow-install.lock` 已写入 `.specify/.gitignore`，由安装器重新生成。
安装 registry、manifest、配置和生成命令保留以便项目级追溯。Vendor Prompt/README 的上游
相对链接不属于项目文档链接门，保留原样，不伪称其经过本项目文档验证。

参考外部治理的分析与采用状态见 [Delivery/Harness 对照评估](delivery-harness-reference-review.md)。
角色导航、调查交接和经验回流已接入现有文档；不表示真实 SD/Ralph 或行为评估已完成。
