# ADR-0004: 以固定 Release 管理 Delivery 安装

- Status: Accepted
- Date: 2026-10-28
- Domain: engineering
- Classification: 约束仓库交付工具的来源、宿主入口和升级方式，属于工程治理。
- Decision owner: 仓库维护者
- Accepted by / date: 用户在 2026-10-28 合并 PR #8，接受 Bundle v0.1.1 接入与治理方案
- Depends on: [ADR-0001](0001-delivery-and-durable-design.md)、[ADR-0002](0002-untrack-historical-feature-artifacts.md)、[ADR-0003](0003-enable-delivery-and-ralph.md)
- Related: [安装说明](../../development/spec-kit-delivery.md)、[ADR-0007](0007-default-slice-delivery.md)
- Supersedes: 无；拟更新 ADR-0003 的手动接入实现，不改变其权限和证据边界
- Superseded by: 无

## Context and drivers

基准 `fdd0c072186ef3cea7f4b3261acd1d82b358ef56` 有项目级拷贝门面和自定义配置，
但没有登记 Delivery 扩展，Workflow 只有基础 speckit；用户级旧技能不能证明项目安装状态。
维护者要求采用已发布产物，避免入口、源码副本与实际命令版本漂移。

## Options considered

1. 保留拷贝或从相邻仓库 `--dev` 安装：依赖本机状态，不符合固定 Release 的要求。
2. 使用 v0.1.0 Bundle：预期最简，但隔离验证中 CLI 1.2.3 拒绝 Workflow Catalog 与
   YAML 的 requirements 不一致；官方示例 CLI 0.16.4 也因 Workflow 来源解析失败而中止。
3. 先用原生组件安装命令完成 bootstrap：八个 v0.1.0 扩展 ZIP 与三个 v0.1.0 Tag
   Workflow，由 CLI 校验、登记和渲染。该路径用于 v0.1.0，不登记虚假的 Bundle 回执。
4. v0.1.1 发布后迁移到 Bundle：修复 Catalog requirements，使用 Bundle 管理 12 个组件，
   同时以 `--keep-config` 保留项目配置和核心任务定制。最终采用此方案。

## Decision

- 使用满足 Bundle 最低要求的 Specify CLI（本次现场为 1.5.0，Bundle 最低要求 1.2.3），
  使用 v0.10.1 发布 Catalog；Bug 按 Bundle pin 为 1.0.1，CLI 1.5.0 实际安装随包补丁 1.0.2，
  Bundle 记录同时保留请求 pin 与实际版本。
- 交付组件由 Bundle 管理，当前固定版本见[安装说明](../../development/spec-kit-delivery.md#固定版本与实际安装方式)。
  逐组件 v0.1.0 仅保留为历史 bootstrap 记录。
  v0.5.0 于 2026-11-26 安装后随 `811f665` 一并提交但未同步本文档，本次升级按实际 registry、
  组件文件和固定 Tag 核对后补齐记录。
- OpenCode 作为当前默认集成，Codex Delivery Skills 与 OpenCode 命令均由安装器注册；
  保留项目任务模板/核心技能定制，不另建路由门面。
- 删除本项目手工拷贝的 sd、speckit-delivery 门面；不删除用户级共享文件或 Fireworks。
- 配置由项目拥有，组件与原生命令由安装器/Bundle 管理；升级须重查来源、差异和定制保留情况。
- Specs 继续本地化，ADR 根保持不变；串行 Ralph、证据要求和禁止自动远端写入不变。
- 安装扩展不授权执行 Hook、Ralph、提交、推送、合并或发布。Hook 自动执行保持关闭。

## Key design and diagrams

公开 Release/Tag -> CLI 校验和登记 -> 项目原生命令 -> 项目 Quality Profile ->
既有质量脚本 -> Harness evidence。此迁移不增加业务依赖、公共 API 或领域源码。
原生完整命令是权威入口；不再维护另一份生命周期 Prompt。

## Consequences and migration

安装可追溯且不依赖相邻源码，但需要跟踪 Bundle/组件版本与项目配置差异。v0.1.0 的
分发问题已由 v0.1.1 修复；v0.1.2 增加 Diagram 扩展和代码上下文步骤，不改变授权、
证据或禁止自动远端写入的边界。v0.1.3 增加范围取证、有界修复复审及快照绑定的独立 Review，
仍不授权自动执行。v0.2.0/0.2.1/0.2.2 增加 Slice 边界、合并策略、Handoff 正文落盘和
中文兜底 PR 模板，但 Publish/Merge 仍需单独授权。项目在 2026-10-30 选择单 PR 路径时
不启用 Stacked/Integration；2026-10-31 由
[ADR-0007](0007-default-slice-delivery.md) 改为默认 `pr_slicing: "auto"`，standalone 或
flagged 切片使用 stacked，integration 仍需单独评审。v0.3.0–v0.3.2 增加 Close、Docs Sync、
方法适配和更严格的证据上下文；v0.4.1 增加由 manifest 管理的 `sd` alias、便携式 runtime
coordinator、恢复/检查点契约和条件式质量/标准刷新；v0.4.2 增加逐任务关闭 transport、
Close outcome 的历史 head/merge proof 和内部 slice/远端 publication group 区分；v0.4.3 增加
`delivery_runtime.py owner-result` 的 native receipt/result 封装和证据哈希，并移除 Feature
在 Ralph 前重复调度的全局 Quality Brief；v0.4.4 补强研究收敛、角色交接、Plan 合作/上下文
计划和设计偏差评审；v0.4.5 补强 Handoff、PR 模板、审查身份、验证缺口和本地 AI Review/Repair
历史，新增行为 eval 输入；v0.4.6 为 Docs Sync 增加项目 README 结构守卫、索引模板和
`project_readme` 配置，默认 `auto`，不增加 runtime 字段、调度器或新审批层；v0.4.7 增加
按需加载的专项审计指导，并强化既有 Explore/Diagnosis/Review/Simplify 的反证、不变量和
消费者影响契约，不新增配置字段或编排器。v0.5.0 注册 Spec Kit 扩展 Hook 与 8 个无参数适配
命令，只复用原生工件，不新增 ticket、预算或审批；v0.6.0 增加逐阶段只读阅读复核、工件语言
契约、审批来源和 `reviewed_head` 的仓库 CI 证据要求，三道正式 Gate 与原生 owner 不变；
v0.7.0 增加引导安装脚本，不改变组件、Workflow、配置键或 runtime schema。v0.8.0 增加
`skill_routes` 与随包固定的成熟 Skill 资源、可选 observe 和 Review 架构小结，v0.8.1
增加 Run export/import、稳定 `metrics` 与 `verify-publication`，v0.8.2 增加公开发布验收
与原子导入；v0.9.0 增加 Doctor 的三类就绪报告、`requirement_test_gate` 和运行指标扩展；
v0.10.1 为 Feature 增加 `task_closure_mode` 的 `batch`/`per-task` 模式、实现提交审计和当前
候选闭环检查。新项目默认 `batch`，未配置该键的已有项目继续 `per-task`，本项目因此保持
既有逐任务闭环。这些键均可选，缺少时保持 `builtin` 路由与 `required` 覆盖门，不改变项目
交付行为。不得用修改发布文件或降级全局 CLI 掩盖未来漂移。升级 Release 或改变宿主时重新
执行隔离验证。用户级旧入口保留供其他项目使用，本项目使用 Bundle 管理的项目级命令。

## Verification and implementation status

隔离项目已验证 v0.1.1 发布 Catalog 的 Bundle 安装和定制保留；目标仓库已从 v0.1.0
逐组件安装迁移到 v0.1.1 Bundle，Bundle 记录拥有 12 个组件，配置和核心任务定制哈希
保持不变。PR #8 已合并为 `2b8b70d`，main 的 Quality 运行 14/14 成功。
v0.1.2 发布后，目标仓库通过 `bundle update` 升级到 13 个组件（新增 Diagram），六个
扩展配置、核心任务技能和任务模板哈希不变；OpenCode 原生命令由 31 个增加到 33 个。
验证结果记录在 [安装 evidence](../../../harness/evidence/delivery-release-installation.md)。
v0.1.3 经隔离副本验证后通过 `bundle update` 安装，仍为 13 个组件，原生命令 33 → 35；
配置与核心任务定制未变。安装一致性验证与 Doctor 的环境/上游路径阻塞分别记录在
[升级 evidence](../../../harness/evidence/delivery-v013-upgrade.md)。
v0.1.4 为 Doctor Reviewer 路径补丁，经隔离副本验证后安装在 v0.1.3 之上；组件数、命令面
和配置契约不变，环境阻塞仍单独保留。记录见
[v0.1.4 evidence](../../../harness/evidence/delivery-v014-upgrade.md)。
v0.2.0 增加 Slice 计划、Slice Gate 和合并策略；v0.2.1 增加 Handoff 正文落盘与
`PR_BODY_PATH` 契约，并让静态 PR 模板安装保持显式 opt-in；v0.2.2 把随包兜底 PR 模板改为
中文。v0.2.2 安装时项目保持 `pr_slicing: "off"` 的单 PR 路径，`stack_provider: manual`、
`use_queue: false`、`final: squash`，以匹配仓库 required linear history；PR 模板使用
v0.2.2 中文兜底及其 `.github` 静态副本。2026-10-31 由
[ADR-0007](0007-default-slice-delivery.md) 改为默认 `pr_slicing: "auto"`，本 ADR 的安装
与来源决策不变。记录见
[v0.2.2 evidence](../../../harness/evidence/delivery-v022-upgrade.md)。v0.3.1 与 v0.3.2
继续使用 Bundle 更新路径，分别加入 package README 同步和方法/证据上下文契约；v0.4.1
在隔离核对 CLI 1.2.3、公开 Catalog、13 个组件和项目配置保留后完成升级，新增原生
`sd` alias、runtime coordinator 及条件式 Quality/Standards 刷新。详细结果见
[v0.4.1 evidence](../../../harness/evidence/delivery-v041-upgrade.md)。v0.4.2 在隔离核对
CLI 1.2.3、公开 Catalog、13 个组件和项目配置保留后完成升级，新增逐任务关闭 transport、
Close outcome 证明与 publication group 规划。详细结果见
[v0.4.2 evidence](../../../harness/evidence/delivery-v042-upgrade.md)。v0.4.3 在确认公开
Catalog、Bundle 组件注册和项目配置保留后完成升级，新增 `owner-result` 及 Feature Workflow
的 Brief 调整。详细结果见 [v0.4.3 evidence](../../../harness/evidence/delivery-v043-upgrade.md)。
v0.4.4 经临时副本升级验证后安装，项目配置与核心定制保留；上游 runtime 和分发回归结果见
[v0.4.4 evidence](../../../harness/evidence/delivery-v044-upgrade.md)。v0.4.5 随后经临时副本
升级验证并显式同步变化后的静态 PR 模板；结果见 [v0.4.5 evidence](../../../harness/evidence/delivery-v045-upgrade.md)。
v0.4.6 经临时副本升级验证，13 个组件和 165 个受保护路径保留，随包 PR 模板未变化、无需同步
静态副本；结果见 [v0.4.6 evidence](../../../harness/evidence/delivery-v046-upgrade.md)。
v0.4.7 经临时副本升级验证，13 个组件和 165 个受保护路径保留，76 个安装文件与 Tag 一致
（另 3 个 Workflow README 属仓库文档、不在安装负载），随包 PR 模板未变化；本机 CLI 已为
1.4.0，Bug 扩展实际生效 1.0.2；结果见
[v0.4.7 evidence](../../../harness/evidence/delivery-v047-upgrade.md)。
本 ADR 的 Accepted 只表示决策获批；不声明真实 Ralph 循环已运行。

v0.4.8 经临时副本演练后安装，165 个受保护文件逐字节保留；Codex 新增 30 个由扩展
registry 拥有的 Skills（含 `speckit-sd` alias），OpenCode 保留 40 个命令。使用原生
`integration use` 依次注册两套入口并恢复 OpenCode 默认集成；固定 Tag 的 Codex 生命周期
探针通过。安装、运行时探针与真实模型交付的边界见
[v0.4.8 evidence](../../../harness/evidence/delivery-v048-upgrade.md)。

v0.4.9 通过正式 Release 的 Bundle 更新路径安装，修复领域子目录 ADR 与设计已批准
配套文档的检查点准入。安装器执行前后，1,461 个受保护的配置、定制、Feature 和运行
文件逐字节保留，76 个安装负载与固定 Tag 一致；之后同步项目版本文档并单独记录
治理输入的新鲜度变化。详情见
[v0.4.9 evidence](../../../harness/evidence/delivery-v049-upgrade.md)。

v0.5.0 于 2026-11-26 安装，但变更随 `811f665` 一并提交，安装指南与本文当前版本未同步；
文档记录仍显示 v0.4.10。v0.7.0 升级前按组件 registry、`.specify/extensions.yml`
和实际命令面核对了该次安装，未把缺失的安装记录当作通过证据。

v0.7.0 通过正式 Release 的 Bundle 更新路径安装，10 个发布资产 SHA-256 与 Release 元数据
一致；Bundle 为 0.7.0、13 个组件，83 个扩展文件与 3 个 Workflow 与固定 Tag 逐字节一致。
637 个受版本控制的受保护文件中，636 个逐字节保留，唯一有意变化的是重注册 Codex 时刷新的
`.specify/integrations/codex.manifest.json`；8 份项目 `*-config.yml` 哈希不变，
`auto_execute_hooks: false` 保持。OpenCode 为 48 个命令文件（47 个点号命令 + `sd` alias），
Codex 为 48 个 `speckit-*` Skills。上游 46 项 runtime、11 项 outcome、5 项 bootstrap
回归和安装态 smoke 全部通过。详情见
[v0.7.0 evidence](../../../harness/evidence/delivery-v070-upgrade.md)。

v0.9.0 经同一提交的隔离 worktree 演练后，通过正式 Release 的 Bundle 更新路径安装；
10 个发布资产的大小与 SHA-256 与 Release 元数据一致，Bundle 为 0.9.0、13 个组件，108 个
扩展文件与 3 条 Workflow 与固定 Tag 逐字节一致。886 个受版本控制文件中，101 个内容更新、
26 个新增（4 个项目文档/记录与 6 份根元数据为显式变化），另有 55 个文件仅工作区行尾差异；
项目自有源码、文档、脚本和 8 份 `*-config.yml` 逐字节保留，
`auto_execute_hooks: false` 保持。OpenCode 为 49 个命令文件（48 个点号命令 + `sd` alias），
Codex 为 49 个 `speckit-*` Skills；运行状态输出与升级前相同。详情见
[v0.9.0 evidence](../../../harness/evidence/delivery-v090-upgrade.md)。

v0.10.1 经同一提交的隔离 worktree 演练后，通过正式 Release 的 Bundle 更新路径安装；
10 个发布资产的大小与 SHA-256 与 Release 元数据一致，Bundle 为 0.10.1、13 个组件，
九个发布扩展的 120 个文件与 ZIP 逐字节相同、三条 Workflow 与固定 Tag 逐字节一致。
安装更新 91 个受版本控制文件的内容并新增 12 个受管模板文件；8 份 `*-config.yml` 与
`.specify/extensions.yml` 哈希不变，`auto_execute_hooks: false` 保持。OpenCode 为 49 个
命令文件（48 个点号命令 + `sd` alias），Codex 为 49 个 `speckit-*` Skills；OpenCode
仍为默认宿主，运行状态仅在 15 条完整状态记录上补充 `task_closure_mode: per-task`。
详情见 [v0.10.1 evidence](../../../harness/evidence/delivery-v0101-upgrade.md)。

## Revision history

- 2026-10-28：根据用户要求提出固定 Release 组件安装方案，记录 Bundle 的实际失败路径。
- 2026-10-28：`speckit-delivery` 源码已对齐 Workflow Catalog requirements、增加分发契约
  校验和 Bundle 安装回归，并将 Bundle 最低 CLI 设为 1.2.3；v0.1.0 Tag 未改变，仍需新
  Release 后复核，因此本 ADR 保持 Proposed。
- 2026-10-28：v0.1.1 已发布并验证公开 Catalog/Bundle 安装；SpawnJoin 已迁移到 Bundle
  0.1.1，配置与核心定制保留。
- 2026-10-28：PR #8 合并为 `2b8b70d`，main Quality 14/14 成功；ADR 由 Proposed 改为
  Accepted。
- 2026-10-28：v0.1.2 发布后，目标仓库以 `bundle update` 升级到 13 个组件；配置与
  核心定制哈希不变，原生命令 31 → 33，ADR 决策不变。
- 2026-10-29：按维护者要求升级固定 Release 至 v0.1.3；隔离验证、配置保留与来源边界不变，
  保留 Doctor 阻塞，不以安装完成替代交付就绪。
- 2026-10-29：升级至 v0.1.4，修复 Doctor 的 Reviewer 模板引用；来源、授权和证据边界不变。
- 2026-10-30：升级至 v0.2.1，接入 Slice 计划/Gate 与 Handoff 正文路径；项目显式保持
  单 PR 线性历史策略，既有 PR 模板和核心定制保留。
- 2026-10-30：升级至 v0.2.2，使用随包中文 PR 模板及其 `.github` 静态副本；组件数、
  命令面和权限边界不变。
- 2026-10-31：按维护者要求由 [ADR-0007](0007-default-slice-delivery.md) 默认启用
  `pr_slicing: "auto"`；固定 Release 安装、来源和权限边界不变。
- 2026-11-05：按维护者要求升级固定 Release 至 v0.4.1；CLI、Bundle 来源、配置保留和
  禁止自动远端写入的边界不变，新增 alias/runtime/条件式刷新能力记录在 v0.4.1 evidence。
- 2026-11-05：按维护者要求升级固定 Release 至 v0.4.2；CLI、Bundle 来源、配置保留和
  禁止自动远端写入的边界不变，新增 task-close/outcome/publication 契约记录在 v0.4.2 evidence。
- 2026-11-06：按维护者要求升级固定 Release 至 v0.4.3；CLI、Bundle 来源、配置保留和
  禁止自动远端写入的边界不变，新增 owner-result/Feature Brief 调整记录在 v0.4.3 evidence。
- 2026-11-07：按维护者要求升级固定 Release 至 v0.4.4；来源、配置和权限边界不变，新增
  研究收敛、角色交接、合作计划和设计偏差契约记录在 v0.4.4 evidence。
- 2026-11-07：按维护者要求升级固定 Release 至 v0.4.5；来源、运行时权限和配置边界不变，
  更新 Handoff/PR 模板并显式同步 `.github` 静态副本，记录在 v0.4.5 evidence。
- 2026-11-09：按维护者要求升级固定 Release 至 v0.4.6；来源、运行时权限和配置边界不变，
  新增 Docs Sync 项目 README 结构契约并显式选择 `project_readme: auto`，记录在 v0.4.6
  evidence。
- 2026-11-18：按维护者要求升级固定 Release 至 v0.4.7；来源、运行时权限和配置边界不变，
  新增专项审计指导与 Explore/Review/Simplify 指导式契约；本机 CLI 为 1.4.0、Bug 实际
  1.0.2，记录在 v0.4.7 evidence。
- 2026-11-21：按维护者要求升级至 v0.4.8，并通过安装器补齐 Codex Delivery Skills；
  保留 OpenCode 默认集成、配置与核心定制。现场 CLI 1.2.3，Bug 依 Bundle pin 为 1.0.1；
  版本差异与验证结果记录在 v0.4.8 evidence。
- 2026-11-21：按维护者要求合并上游修复并发布 v0.4.9，再经临时副本演练更新当前
  项目。来源固定、配置与运行记录保留、OpenCode 默认集成和原有授权边界保持；
  分层 ADR 与配套文档准入修复的安装验证记录在 v0.4.9 evidence。
- 2026-11-25：Handoff 与 GitHub 改用同一份项目 PR 模板，供最终发布层声明共享证据。配置归属和升级核对方式见[安装说明](../../development/spec-kit-delivery.md#项目配置)。
- 2026-11-25 通过固定 Release 将 Bundle 升至 v0.4.10。发布证据校验、Close 回归及双宿主安装结果见 [v0.4.10 安装记录](../../../harness/evidence/delivery-v0410-upgrade.md)。
- 2026-11-26：Bundle 实际升至 v0.5.0，新增扩展 Hook 适配与 `delivery_runtime.py active`；
  该次变更随 `811f665` 提交，安装指南与本文档未同步，且 Codex 登记被移除。来源与权限
  边界未变；缺失记录在 v0.7.0 升级时按实际文件补齐。
- 2026-11-29：按维护者要求升级固定 Release 至 v0.7.0，补齐 v0.5.0–v0.7.0 的差异记录并
  恢复 Codex/OpenCode 双宿主登记。组件、Workflow、配置键和授权边界不变；发布资产、
  逐文件一致性、受保护配置和上游回归结果见 [v0.7.0 安装记录](../../../harness/evidence/delivery-v070-upgrade.md)。
- 2026-12-08：经隔离演练，从 v0.7.2 升至固定 Release v0.7.3。双宿主入口、项目配置和
  本地运行记录的复核结果见 [v0.7.3 安装记录](../../../harness/evidence/delivery-v073-upgrade.md)。
- 2026-12-13：按维护者要求经隔离 worktree 演练，从 v0.7.3 升至固定 Release v0.9.0，
  跨过 v0.7.4–v0.8.2 一并核对。来源、双宿主默认宿主、配置归属和授权边界不变；新增的
  `skill_routes`、`method_adapters`、`requirement_test_gate` 保持缺省，发布资产、
  逐文件一致性、受保护配置和检查结果见
  [v0.9.0 安装记录](../../../harness/evidence/delivery-v090-upgrade.md)。
- 2026-12-16：按维护者要求经隔离 worktree 演练，从 v0.9.0 升至固定 Release v0.10.1。
  新增的 `task_closure_mode` 在本项目缺省，已有运行继续使用 `per-task`；来源、双宿主
  默认宿主、配置归属和授权边界不变，发布资产、逐文件一致性、受保护配置和检查结果见
  [v0.10.1 安装记录](../../../harness/evidence/delivery-v0101-upgrade.md)。
