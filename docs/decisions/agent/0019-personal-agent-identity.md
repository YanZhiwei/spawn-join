# ADR-0019: Personal Agent 产品身份与一次性更名

- Status: Proposed
- Date: 2026-11-29
- Domain: agent
- Classification: 约束个人目标执行宿主的公开安装/导入/命令身份及新数据标识，属于 agent 产品组合层。
- Decision owner: 仓库维护者
- Accepted by / date: 未接受；等待设计与后续实现审查
- Depends on: [ADR-0015](0015-personal-assistant-host-boundary.md)、[ADR-0016](../engineering/0016-desktop-first-service-ready-packages.md)、[ADR-0018](../engineering/0018-agent-work-package-boundary.md)
- Related: [包边界](../../architecture/package-boundaries.md)、[ADR-0010](0010-deepagents-product-boundary.md)
- Supersedes: 无；本提案仅调整应用身份，原职责与安全决策继续有效
- Superseded by: 无

## Context and drivers

在基准 `e5959d754a7f61158c77cce720bf560b5ce31f04`，现有 personal-assistant app 已组合目标执行、HITL、工作区与恢复能力。维护者要求定位为 Personal Agent，并明确完整更名、无需旧数据兼容。
名称出现在 Distribution、Python namespace、console script、默认目录、宿主名、新目标 kind 以及 CI/质量/发布清单；只改 README 会形成多个身份。旧数据与仓库外消费者的迁移风险已披露，不代表已经验证它们。

## Options considered

1. 仅改展示文案：改动少，但安装/导入/命令仍保留旧产品身份，不满足完整更名。
2. 一次性更名同一 app，无旧入口兼容别名：身份统一，维护面最小；调用方须切换入口，旧数据不作兼容承诺。采用。
3. 保留双包/namespace/CLI wrapper：有额外长期维护成本，当前没有已确认消费者要求，且旧数据兼容已排除。不采用。

## Decision

产品定位为 **Personal Agent（个人智能体）**：面向个人目标、在工作区和人工授权边界内持续执行任务的本地 Agent 宿主。
规范路径为 `packages/apps/personal-agent`，Distribution/CLI 为 `spawn-join-personal-agent`，导入为 `spawn_join_personal_agent`，默认宿主名为 `personal-agent`，默认平台数据根后缀为 `spawn-join/personal-agent`，新目标 kind 为 `personal-agent.goal`。
旧包名、namespace 和 CLI 别名不保留；不迁移、搜索、合并、改写或删除旧用户数据。新版本自身的任务/审批/恢复契约继续保持。
app 仍拥有 CLI/HITL、工作区装配与资源生命周期；agent-work 和 agent-deepagents 的职责、API、依赖方向不变。不借更名完成 CLI 队列迁移或增加记忆、IM/UI、权限和服务端适配器。

## Key design and diagrams

本决策没有新的组件或调用边，名称映射足以说明变化，故不新增图。
同层级迁移受跟踪文件，重建本地环境；版本、许可证、依赖范围及第三方锁版本保持。通用 assistant 消息/协议角色和历史归因不替换。

## Consequences and migration

使用者改用新安装、导入与命令，开始使用新默认位置；旧环境和数据由其拥有者保留，不提供自动迁移器，也不新增旧 schema 识别机制。代码回滚不会把新数据转换为旧身份。
必须同步包清单、文档、质量/CI/发布配置，防止“源码可导入但安装命令不可用”。隔离 wheel 必须验证 metadata、entry point、py.typed 与真实 CLI --help；既有业务回归保持。
重新评估条件：确认存在需要兼容的外部消费者，或用户另行要求旧数据/入口迁移。届时单独评估，不在本次加入推测性兼容层。

## Verification and implementation status

当前仅为 Proposed，尚未实施。命名、业务回归、隔离入口、远端 CI 均未因本提案而被验证；Plan 文档检查不替代这些结果。
源码基准为当前 app 的 config.default_data_dir、cli.main、host.open_host_session、work.runtime.GoalRuntime 及 manifest；长期契约不依赖被忽略的 Spec 文件。
原 ADR-0015/0016/0018 保持 Accepted；本提案不提前修改其生命周期。最终接受须与实际 reviewed HEAD、当前文档和维护者决定核对。

## Revision history

- 2026-11-29：根据维护者的定位与完整更名要求提出产品身份及无迁移方案。
