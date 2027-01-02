<!-- sd-governance: harness@5 -->
# SpawnJoin Harness 使用契约

本页负责编码宿主的入口、共享安装、恢复与验证。授权和交付路线见 [AGENTS.md](../../AGENTS.md)，产品检查由 [质量门](quality-gates.md) 维护。

<!-- sd-section: hosts-and-entrypoints -->
## 1. 实际宿主与指令入口

| 宿主 / integration | 入口 | 指令来源 | 验证入口 |
| --- | --- | --- | --- |
| OpenCode / `opencode` | `/sd`（含 `start`、`continue`、`sync`）和 `/speckit.*` | 根 `AGENTS.md`、`.opencode/commands/` 与 `.specify/integration.json` | `specify integration status` 验证托管文件，OpenCode 的命令发现与实际调用验证宿主。 |

`.specify/extensions.yml` 拥有原生 hooks 注册。Decision 在 Plan 前和适用 Bug Fix 前提供 ADR，在 Plan 后提示长期设计取舍。Delivery 在 Specify/Clarify、Tasks、Implement 前后提供 `clarify-check`、`tasks-check`、`implement-check` 和 `review-ready` 收口。项目自有扩展 `tools/speckit/project-stage-skills` 仅保留 `before_plan` 的架构设计 handoff；`.specify/skill-config.yml` 使用 `schema_version: "1.0"` 的 `profiles`，将 `architecture-design` 绑定到 `.agents/skills/architect/SKILL.md`（土豆姐 `poteto/plugins` pstack 的 `architect`，依赖同批保留的 `how`、`why`、`arena`、`interrogate` 与 `principle-*` Skill；`before_plan` handoff 调用时须要求在设计核查点停止（如 `with checkpoint`），返回 Plan 后再进入 Phase D 实现），将 `ready-for-review` 绑定到 `.agents/skills/open-code-review-delegate/SKILL.md`（Alibaba Open Code Review 委托模式，复用宿主模型，需要 `ocr` CLI，不要求独立 OCR Provider），由 Delivery `review-ready` 收口调用。`speckit.delivery.skill` 统一处理 `handoff`、`method` 和 `delegate` 三种模式。

项目已注册 OpenCode 项目级 Host Hook：`.opencode/plugins/sd-harness/index.js` 调用 `.specify/extensions/delivery/scripts/delivery_harness.py`，在 `context` 与 `execute.before`（`shell`、`edit`、`write`）执行时恢复工作区上下文并检查受支持操作；`uv` 环境已按 `SessionStart` 完成准备，实际宿主事件验证以 OpenCode 会话记录为准。

<!-- sd-section: installation-and-shared-files -->
## 2. 安装、共享文件与缓存

- `.specify/init-options.json`、三类 catalog 配置与 `.specify/bundle-records.json` 记录安装基线。当前为 Spec Kit CLI 1.5.1、Delivery Bundle v0.14.1、OpenCode integration、Python 脚本。Bundle 请求 Bug 1.0.1，该 CLI 使用自带的 1.0.2，实际版本见 `specify extension list`。
- 从已包含治理文件的检出运行 `specify integration status` 和 `specify bundle list`。需要独立重装时使用 [v0.14.1 发布说明](https://github.com/YanZhiwei/speckit-delivery/releases/tag/v0.14.1) 的固定 catalog、`--integration opencode --script py` 和 `specify bundle install speckit-delivery --version 0.14.1`。现有安装升级时先将三类 catalog URL 固定到目标版本，再执行 `specify bundle update speckit-delivery` 和 `specify integration use opencode`。升级后运行 `uv run --script .specify/extensions/delivery/scripts/hook_check.py --json` 核对关键 Hook 接线；`status: verified` 只证明接线，`execution: unverified` 仍需宿主实测。先在临时检出确认升级保留项目配置。
- `.agents/skills/` 保存项目本地第三方 Skill 的原始字节，architecture SKILL 的 pstack 依赖闭包（`architect`、`how`、`why`、`arena`、`interrogate` 与被引用的 `principle-*`）随入口一起保留，不单独改动上下游文件。`.specify/skill-config.yml` 和 `tools/speckit/project-stage-skills/` 随 Git 共享；后者用 `specify extension add --dev tools/speckit/project-stage-skills` 安装，Hook 绑定变化时加 `--force` 重装。`skill-config.yml` 的 `profiles` 使用 `mode: handoff|method|delegate`、对应选择器和 `entrypoint`；方法/委派还须固定 `origin`、`revision` 和 `resources` 摘要，读取前用 `skill_profiles.py` 解析。当前 `ready-for-review` 使用 `open-code-review-delegate` 委托模式（`ocr delegate` 选择文件与规则，由宿主模型分析，无需独立 OCR Provider，仍需 `ocr` CLI）；如改用原生模式，先执行 `ocr config provider` 和 `ocr config model`。
- `.opencode/commands/`、受管 `.specify/` 资源和仓库 PR 模板随 Git 共享。根 `.gitattributes` 固定受管文本的 LF，第三方固定 Skill 资源保持原始字节。安装目录里的锁和 catalog 缓存由根 `.gitignore` 排除。

<!-- sd-section: workspace-and-permissions -->
## 3. 工作区与权限

工作区采用 `ephemeral` 策略。`specs/`、`.specify/bugs/`、`.specify/delivery/`、工作流运行记录与 `feature.json` 留在本地。续跑时核对原分支、HEAD、工作区、当前 Feature 或 Bug 记录和现有改动。跨工作区恢复须取得原工件或经授权的交接；有实际 Feature 路径时，可向 Git 策略助手传 `--feature-dir` 验证。凭据与其他授权读 [Agent 入口](../../AGENTS.md)。

<!-- sd-section: reproducible-verification -->
## 4. 可复现验证

| 层次 | 验证入口 | 应观察到的结果 | 范围 |
| --- | --- | --- | --- |
| 安装和检出 | 在干净检出执行 `specify integration status`、`specify bundle list`，核对 `.opencode/commands/sd.md` 和 PR 模板。 | Bundle v0.14.1，托管文件无缺失或修改，PR 模板与同版资源一致。 | 在 Windows checkout 和 Linux 环境分别留存证据。 |
| 原生脚本 | 在临时 Git 检出执行 `create_new_feature.py`、`setup_plan.py`、`setup_tasks.py --json`，脚本位于 `.specify/scripts/python/`。执行 `delivery_git_policy.py check --artifact-policy ephemeral`，用 `--shared-path` 核对精确共享文件。 | Spec、Plan 和 Tasks 输入指向同一 Feature，重跑 Plan 保留已有内容，工作工件被忽略。 | 可验证路径、脚本、Git 策略和模板。 |
| 真实宿主 | 在专用临时检出运行 `/sd help`，再触发一项仅规划的行为变更，检查 native Plan 与 Tasks 的 hook 回报及验收任务。 | 宿主调用正确的入口，生成的工件能关联关键验收和已有测试，交付范围停在所请求的阶段。 | 该结果取自宿主回复和实际工件。产品功能则按验证地图实测。 |

<!-- sd-section: user-paths -->
## 5. 用户路径配方

Personal Agent、模型同步和 DeepAgents 的离线使用配方由 [验证地图](verification-map.md) 维护。本页的 smoke 关注编码工具和交付路线。

<!-- sd-section: maintenance -->
## 6. 维护

宿主、版本、权限、平台或规则入口变化时运行 `/sd sync`。优先修正负责该事实的文档、命令或测试，并验证干净检出与受影响路径。阶段结果与限制保留在对应 PR 或验收记录。
