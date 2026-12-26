<!-- sd-governance: python-conventions@1 -->
# Python 约定

本页维护 Python 实现约定。各包使用 `src/` 布局，公开导出以代码和包 README 为准。可执行检查见 [质量门](quality-gates.md)，通用原则见 [Constitution](../../.specify/memory/constitution.md)。

<!-- sd-section: types-and-interfaces -->
## 类型与接口

用 `Protocol` 表达可替换的执行器或存储边界，用 `dataclass`、`Enum` 或经校验的模型表示有含义的状态和约束。外部 SDK 或解析结果的宽类型在适配边界收窄。新增忽略标记应尽量局部，说明它覆盖的外部类型或行为。

<!-- sd-section: structure-and-resources -->
## 结构、异常与资源

资源生命周期优先用 `with`、`async with` 或现有会话入口表达。将上游异常映射为项目错误时使用 `raise ... from exc` 或等价的原因链。跨包复用经公开入口，导入新依赖时核对对应 manifest。

<!-- sd-section: concurrency-and-external-services -->
## 并发、持久化与外部调用

在异步路径使用所属适配器的异步 I/O 接口，按资源契约处理取消、超时并等待后台任务结束。现有 WorkStore、Scheduler 或审批对象拥有数据不变量，调用方通过其接口完成状态迁移。

<!-- sd-section: tests-and-checks -->
## 测试与检查

在所属包的 `tests/` 验证公开行为，依赖范围和夹具选择见 [测试策略](testing-policy.md)。检查项目代码时将 `.venv/`、构建缓存与安装器目录排除在产品源码检查范围外，Harness 验证单独检查安装资源。
