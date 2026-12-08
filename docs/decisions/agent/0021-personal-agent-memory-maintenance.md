# ADR-0021: Personal Agent 记忆维护、文件格式与安全边界

- Status: Proposed
- Date: 2026-12-06
- Domain: agent
- Classification: 约束 Personal Agent 的长期记忆所有权、持久化格式、自动维护和回滚语义，属于 agent 产品组合层的 durable data/security 决策。
- Decision owner: 仓库维护者
- Accepted by / date: 未批准
- Depends on: [ADR-0010](0010-deepagents-product-boundary.md)、[ADR-0015](0015-personal-assistant-host-boundary.md)、[ADR-0019](0019-personal-agent-identity.md)
- Related: [ADR-0012](0012-deepagents-official-p0.md)、[ADR-0017](0017-mcp-product-integration.md)
- Supersedes: 无（扩展 ADR-0015 的记忆排除项）
- Superseded by: 无

## Context and drivers

ADR-0015 把记忆（langmem、BaseStore、embeddings、记忆文件开发）明确排除在 v1 之外，并留下
`SupervisorSpec.store`/`memory` 接缝。Personal Agent 基本版本重新讨论记忆后，用户做出以下决定：

1. agent 自动生成和维护记忆，保留变更历史并支持查看/回滚；不逐次批准；
2. 采用 Claude 风格的结构化笔记：用户偏好、用户纠正、项目上下文、引用位置；不保存会话摘要
   或完整对话；
3. 记忆按工作区隔离，位于 `<workspace>/memory/`；不同工作区不共享。

外部证据：Claude Code 的 auto memory 使用 `MEMORY.md` 索引 + topic 文件，按仓库隔离；
Codex Memories 使用 `MEMORY.md`/`memory_summary.md`/`raw_memories.md`/rollout summaries。
两者都不把完整对话原文当长期记忆。基础版本只需要文件型结构化笔记，不需要向量检索。

约束：

- 记忆是上下文，不是隐藏系统指令；用户和工具证据优先；
- 不得持久化密钥、令牌、私钥或未脱敏个人数据；
- 记忆写入不能获得超出工作区的文件系统权限；
- 不新增 Distribution，不改变 `agent-deepagents` 公共 API。

## Options considered

1. **文件型结构化笔记 + 专用记忆工具（采用）**：`MEMORY.md` 索引 + `topics/` + `versions/`，
   agent 通过 `memory_write`/`memory_read` 维护；用户可查看/编辑/回滚。
2. **`mem0`/`langmem` 语义记忆**：需要向量存储/embedding，`langmem` 仍 pre-1.0，超出基础版本。
3. **每次会话后由模型批量抽取**：额外模型调用、非确定性、离线测试成本高；且容易保存会话摘要，
   与用户决定冲突。
4. **单文件 `MEMORY.md`**：容易膨胀；无法按需读取，索引/内容混在一起。
5. **直接让 agent 用 `edit_file` 写记忆**：无法区分记忆与普通工作区文件；要么自动放行
   `edit_file`（不安全），要么逐次审批（违背自动维护决定）。

## Decision

采用选项 1，并确定以下长期契约：

### 文件布局

```text
<workspace>/memory/
├── MEMORY.md                         # 索引，加载到 system prompt
├── topics/<note-id>.md               # 当前笔记
└── versions/<note-id>/<ts>-<seq>.md  # 每次写入/回滚的版本快照
```

### 笔记类型与格式

- 类型固定为 `user`（用户偏好）、`feedback`（用户纠正）、`project`（项目上下文）、
  `reference`（引用位置）。
- frontmatter 至少包含 `schema_version`、`id`、`type`、`title`、`created_at`、`updated_at`、
  可选 `source_session`；正文为 Markdown。
- `id = <type>-<slug(title)>`；只允许安全字符；正文上限 8 KiB。
- `MEMORY.md` 每行只保存 type、title、id；由宿主从有效 topic 重建。

### 自动维护

- `MemoryConfiguration` 只加载 `MEMORY.md` 索引；`memory_read` 按需读取 topic。
- agent 通过专用 `memory_write` 工具写入；该工具只允许写 `memory/`，不接受任意路径。
- 每次写入先创建版本快照，再原子更新 topic 与索引；回滚生成新版本，不删除历史。
- 用户可查看/编辑/删除；删除默认保留版本，`--purge` 才删除版本目录。
- `--no-auto-memory` 关闭自动写入，但已有记忆仍可读。

### 安全边界

- 写入前执行敏感信息模式检查（至少常见 API key/token/private key/password 模式）；命中拒绝。
- 该检查是启发式，不是完整 DLP；用户仍需审查记忆文件。
- 记忆内容不包含完整对话或会话摘要；会话历史由 checkpointer 单独保存。
- 记忆是上下文，不是指令；agent 必须优先用户请求、安全策略和工具/代码证据。

## Key design and invariants

- 工作区隔离：不同 `<workspace>` 的 `memory/` 互不读写；不自动迁移。
- 单写者：同一数据目录单宿主进程；记忆文件写入使用临时文件 + `os.replace`。
- 索引一致性：索引每次从 topic 重建；无效 topic 返回可定位错误，不静默丢弃。
- 版本不可变：历史版本只追加；回滚是新的写入，不是删除历史。
- 公共 API：`MemoryNote`/`MemoryVersion`/`MemoryStore` 由 app 显式导出；内部路径不成为公共契约。
- `agent-deepagents` 的 `MemoryConfiguration`/`MemoryMiddleware` 保持唯一装配权威；app 只提供
  sources、工具和系统提示。

## Consequences and migration

收益：

- 用户可检查、编辑、回滚，避免黑盒记忆；
- 不需要向量库/云服务，桌面离线可用；
- 专用工具避免把通用文件写权限自动放行；
- 与 Claude 风格结构化笔记一致，后续可独立扩展会话摘要/语义检索。

成本与限制：

- 敏感信息检查不是完整 DLP；
- 记忆内容可能过时/被 prompt injection 影响，需要用户审查；
- 不提供语义检索；agent 只能读索引和按需 topic；
- 版本目录会增长，用户可手动清理；
- 不做多进程/多机同步。

迁移：

- 无旧记忆数据迁移；首次启动按需创建 `memory/`。
- 旧版本代码不读取 `memory/`；回滚代码不删除记忆。
- 未来若引入会话摘要/语义检索，应创建新的 ADR，不修改本决策的历史。

## Verification and implementation status

本 ADR 为 **Proposed**，尚未实现。计划验证：

- `test_memory.py`：布局、frontmatter、索引重建、类型/大小/敏感信息、原子写、工作区隔离；
- `test_memory_tools.py`：`memory_write`/`memory_read` 路径收窄、回滚、禁用自动维护；
- `test_host_assembly.py`：`MemoryConfiguration` source、系统提示、工具接线；
- 端到端：聊天中自动写入、重启后加载、回滚后下一次会话反映变化。

实现与证据将在本 Feature 的后续阶段补充；本 ADR 不把计划写成已验证结果。

## Revision history

- 2026-12-06：根据用户 Q1–Q3 决定和 Claude/Codex 记忆证据，提出文件型结构化记忆、自动维护、
  版本回滚和敏感信息边界；状态 Proposed。
