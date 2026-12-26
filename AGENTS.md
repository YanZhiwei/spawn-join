<!-- sd-governance: agents@7 -->
# SpawnJoin 项目协作与工程规则

<!-- sd-section: governance-layers -->
## 0. 当前阶段与治理分层

先读 [Constitution](.specify/memory/constitution.md)，再从 [文档索引](docs/README.md) 打开与改动相关的规则。产品用法见根 README 与包 README。OpenCode 入口及恢复说明见 [Harness](docs/development/harness.md)。

按系统或平台规则、用户当前明确要求、Constitution、更深层项目规则、本文件和现有约定的顺序处理冲突。记录冲突和影响，宪法例外按其治理条款审批。提交、推送、发布、远端写入及不可逆操作在明确授权范围内执行。

<!-- sd-section: delivery-lanes -->
### 0.1 选择交付路线

| 变更 | 执行入口 |
| --- | --- |
| 窄范围文档或行为保持改动 | 确认影响路径，直接修改并运行适用检查。 |
| 需要诊断的缺陷 | 用 `/sd` 进入 `speckit.bug.assess` → `speckit.bug.fix` → `speckit.bug.test`。 |
| 新增行为或需要设计的变更 | 用 `/sd` 进入 `speckit.specify` → `speckit.plan` → `speckit.tasks` → `speckit.implement`，有实质歧义时用 `speckit.clarify`。 |
| 治理或宿主漂移 | 用 `/sd sync` 核对已有治理；首次初始化用 `/sd init`。 |

<!-- sd-section: planning-and-evidence -->
### 0.2 规划、执行与证据

- 改变行为、公共契约或持久化时，**在 `spec.md` 中明确要求验证任务**，列出成功路径、相关失败与兼容场景。`plan.md` 指出验证入口和适用 ADR，`tasks.md` 为关键验收项列出对应的测试执行或回归任务。已有测试能覆盖时引用现有用例。缺陷修复把同样的回归义务写入官方 Assessment，并在 Bug Test 中验证。
- `speckit.tasks` 生成后核对 `after_tasks` 的建议及关键验收项的覆盖，补齐遗漏再实施。反馈影响范围或设计时回到对应原生工件。
- `tasks.md` 是唯一任务队列。同一任务选择 `speckit.implement` 或 `speckit.ralph.run`；Ralph 用于需要按 Story 检查点的工作，提交及并行 Agent 操作遵守已有授权。恢复及工件位置见 [Harness](docs/development/harness.md#3-工作区与权限)。

<!-- sd-section: architecture-ownership -->
## 1. 确认项目与架构归属

从 [仓库地图](docs/architecture/repository-map.md) 找到受影响包和调用者，再核对 manifest、公开入口、[架构边界](docs/architecture/boundaries.md) 和 [适用 ADR](docs/decisions/README.md)。

<!-- sd-section: baseline -->
## 2. 修改前锁定基准

核对 `git status --short --branch`、`git rev-parse HEAD`、现有改动、实际契约及验收入口。修改行为前确认可观察基线，基线跑不通时记下限制和可用证据。

<!-- sd-section: source-discovery -->
### 源码检索

仓库根存在 `.codegraph/` 时，理解或定位源码先用 CodeGraph，再按需检索。未建立索引的工作区可直接检索源码。

<!-- sd-section: design-and-implementation -->
## 3. 设计与实施

在已确认的职责、契约及影响范围内实施。跨包边界或长期取舍按 [代码维护规则](docs/development/code-governance.md) 和 [ADR 流程](docs/decisions/README.md) 处理。

<!-- sd-section: review -->
## 4. 代码、数据与文档审查

<!-- sd-section: code-and-types -->
### 4.1 代码与类型

按 [Python 约定](docs/development/python-conventions.md) 评审调用契约和资源生命周期。选择 [质量门](docs/development/quality-gates.md) 中的适用检查。

<!-- sd-section: data-and-authorization -->
### 4.2 数据、授权与外部服务

按 [架构边界](docs/architecture/boundaries.md#2-数据外部系统与故障边界) 核对凭据、审批、外部副作用和失败恢复。涉及网络服务时先确认授权、出站数据、成本及失败状态。

<!-- sd-section: docs-and-decisions -->
### 4.3 文档与长期决策

更新实际拥有该事实的文档及受影响的引用。工件交接和双语维护按 [文档规则](docs/README.md) 执行。

<!-- sd-section: verification-and-delivery -->
## 5. 验证与交付

执行 [质量门](docs/development/quality-gates.md) 与 [验证地图](docs/development/verification-map.md) 中匹配变更的检查。在同一 PR 记录命令、范围、结果、未覆盖项及必要的迁移或回滚说明，分别说明本地和远端证据。交付前核对 `git diff --check` 和工作区状态。
