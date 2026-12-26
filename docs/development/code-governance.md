<!-- sd-governance: code-governance@1 -->
# SpawnJoin 代码设计与维护规范

适用于 `packages/` 的源码、测试和示例。原则见 [Constitution](../../.specify/memory/constitution.md)，包之间的约束见 [架构边界](../architecture/boundaries.md)。

<!-- sd-section: responsibilities-and-reuse -->
## 1. 职责、复用与抽象

按 [仓库地图](../architecture/repository-map.md) 找到行为拥有者和现有扩展点，再决定放置位置。通用字段读取优先复用 `spawn_join_common.FieldReader`，协议特有的默认值和解释留在所属实现。跨包依赖变更同时核对消费者的 manifest 和适用锁文件。

<!-- sd-section: contracts-and-state -->
## 2. 类型、状态与错误

修改包公开导出、`model.yaml`、元数据快照、CLI 输出或持久数据前，核对现有消费者和输入版本。计划应写明变更后的行为、适用兼容期及失败后的恢复方式。补充包 README 和覆盖旧输入的回归用例。具体实现见 [Python 约定](python-conventions.md)。

<!-- sd-section: legacy-and-refactoring -->
## 3. 重构与遗留代码

先记录待保留的接口、可观察输出和副作用。删除导出或实现前核对静态调用者、配置、注册入口及安装后消费者。重构中发现额外问题时按 [技术债](technical-debt.md) 记录责任和退出标准。

<!-- sd-section: review-and-proof -->
## 4. 审查与验证

评审核对职责位置、兼容性、迁移、可重试副作用和资源释放。把可执行证据绑定到 [质量门](quality-gates.md) 中的适用命令。改变多个包的长期设计时，从 [ADR](../decisions/README.md) 取得或提出相应决定。
