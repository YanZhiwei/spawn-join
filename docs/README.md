<!-- sd-governance: documentation@5 -->
# SpawnJoin 文档规则

<!-- sd-section: layout-and-ownership -->
## 1. 文档布局与职责

| 入口 | 拥有 | 内容放在哪里 |
| --- | --- | --- |
| [Agent 入口](../AGENTS.md) | 阅读顺序、授权边界和交付路线 | 跨功能原则和例外见 [Constitution](../.specify/memory/constitution.md)。 |
| [项目 README](../README.md) / [English](../README.en.md) | 产品概览、最短示例与包导航 | 公共用法、配置与限制由各包的中英文 README 维护。 |
| [仓库地图](architecture/repository-map.md) | 当前包的职责、公开入口与对应 manifest | 生效约束与验证方式见 [架构边界](architecture/boundaries.md)，长期取舍见 [ADR](decisions/README.md)。 |
| [质量门](development/quality-gates.md) | 本地命令、CI、发布验收及远端规则 | 工具参数以 manifest 和工作流为准，例外与退出策略见 [技术债](development/technical-debt.md)。 |
| [测试策略](development/testing-policy.md) | 测试分层、选择、夹具和回归证据 | 可重跑的用户路径见 [验证地图](development/verification-map.md)。 |
| [Harness](development/harness.md) | 宿主发现、版本、可移植性和恢复 | 产品入口由包和验证配方拥有。 |
| [代码治理](development/code-governance.md) | 改动边界、兼容性、重构审查 | Python 实现细节见 [Python 约定](development/python-conventions.md)。 |
| [ADR 索引](decisions/README.md) | 长期决策、编号、批准、替代及历史入口 | 历史记录可作背景，当前实现以代码、公开契约和生效 ADR 为准。 |

<!-- sd-section: directory-and-naming -->
### 目录与命名契约

`architecture/` 维护架构，`development/` 维护开发与验收，`decisions/` 维护 ADR。页面文件名用小写 kebab-case，ADR 使用 `NNNN-<slug>.md`。内容新增、移动或删除时更新上表和受影响引用。为当前确有维护需求的主题建立页面，并复用原有权威路径。

<!-- sd-section: readme-contract -->
## 2. README 契约

根 README 提供项目背景、最短可运行示例、包与开发入口。包 README 负责该包的公开契约、配置、示例和限制。中英文成对更新并互相链接，保持版本、命令、行为和导航一致。治理和 PR 正文默认使用中文，路径、命令、API 名及状态保持字面。图示按需放入负责解释该主题的文档，引用实际代码或配置。

<!-- sd-section: content-and-maintenance -->
## 3. 内容与维护

实现事实以源代码、manifest、声明式配置和可验证输出为准。改动 API、配置、权限、依赖、迁移或 CLI 时更新相应权威文档。记录计划能力与未执行检查的状态。样例和交付证据使用合成或脱敏数据，避免密钥、令牌、真实数据及本机路径。生成内容从源重新生成。

<!-- sd-section: delivery-artifact-handoff -->
### 从当次交付沉淀长期内容

| 需要长期保留的事实 | 维护位置 |
| --- | --- |
| 已交付行为、接口、配置与限制 | 包 README 或公开契约 |
| 已接受设计、依据与取舍 | [ADR](decisions/README.md) |
| 持续回归的场景 | 现有测试，必要时另在 [验证地图](development/verification-map.md) 提供复跑入口 |
| 本次范围、验证结果、未覆盖项与候选版本 | 同一 PR 与 CI 记录 |

工作中的 Spec、Bug 报告和恢复按 [Harness](development/harness.md#3-工作区与权限) 所述保留。共享文档引用可从 Git 或 PR 取得的证据。缺陷改变长期设计时按 ADR 生命周期处置。

<!-- sd-section: architecture-decisions -->
## 4. 架构决策

[ADR 索引](decisions/README.md) 拥有编号、状态、批准和替代规则。迁移 ADR 路径时同步更新索引、Delivery、Decision 和已采用的扩展配置。

<!-- sd-section: verification -->
## 5. 验证

文档变更核对相对链接、锚点、事实和适用中英文内容，再通过 `git diff --check`。受管文档按 [质量门](development/quality-gates.md) 执行 SD 模板检查。实际验证结果留在当次 PR。
