# Evidence — CI 允许 Linux job 切到 self-hosted runner（Lightweight）

## Identity and scope

- **route**: Lightweight（只改 CI runner 选择，无产品源码、依赖或运行时行为变化）
- **feature_id**: 不适用（独立 CI 配置改动，非 Feature run）
- **phase_id**: `ci-self-hosted-runner`
- **base_revision**: `b6473644f0dd941a78f6e9a6f44fb38c32fe2bdb`
- **head_revision**: working-tree（分支 `ci/self-hosted-runner`；实际发布提交见 PR 的 `headRefOid`）
- **working_directory**: `D:\Repos\spawn-join`
- **recorded_at**: 2026-12-13
- **environment**: Windows 10.0.26300；PowerShell 7；uv；actionlint 1.7.12.25
- **result**: pass

## Changed paths

- `.github/workflows/quality.yml`：`packages`、`governance`、`quality-gate` 三个 job 的
  `runs-on` 改为仓库变量驱动。`CI_LINUX_RUNNER` 默认 `["ubuntu-latest"]`，`CI_WINDOWS_RUNNER`
  默认 `["windows-latest"]`。未设置变量时行为与改动前完全一致。自托管 Linux 上的 `packages`
  job 额外设 `UV_PYTHON_PREFERENCE=only-managed`。
- `scripts/quality.ps1`：personal-agent 的 MCP 装包探针在 `mcpServers.env` 显式传递
  `HOME`、`PATH`、`USER` 与 `LD_LIBRARY_PATH`，修复自托管 runner 上的子进程启动失败。
- `harness/build-log.md`：登记本次改动。
- `harness/evidence/ci-self-hosted-runner.md`：本记录。

## Design notes

- GitHub Actions 没有 runner 失败回退，切换必须显式。变量驱动是为了让 self-hosted 与
  GitHub-hosted 之间可切换而不改文件，和 `activa` 已有的 `CI_LINUX_RUNNER` 约定一致。
- Windows 矩阵保留 `windows-latest`：公开仓库的标准托管 runner 独立免费，且仓库存在
  真实 Windows 专属路径（`default_data_dir()` 的 `%LOCALAPPDATA%` 分支、NTFS junction 的
  目录链接校验、`zmq.asyncio` 的 selector event loop），移除会失去唯一执行环境。
- `matrix.package` 未改动，`package-coverage.ps1` 的比对输入保持 9 个 Distribution。

## Verification

| Actual command/check | Exit | Result |
|---|---:|---|
| `uvx --from actionlint-py==1.7.12.25 actionlint -no-color` | 0 | 工作流无告警 |
| PyYAML `safe_load` 读取三处 `runs-on` | 0 | 折叠标量折叠为单行表达式，`${{ ... }}` 未被换行截断 |
| 7 段内嵌 Python 探针 `py_compile` | 0 | 全部通过 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check structure` | 0 | 0 error；含包覆盖比对 |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check docs` | 0 | 235 shared files / 1109 local links |
| `pwsh -NoProfile -File scripts/quality.ps1 -Check governance` | 0 | 0 error，4 条既有 freshness warning |
| `git diff --check` | 0 | 无空白错误 |

## CI finding on the self-hosted runner

首次 PR CI（run `49073733511`）在自托管 runner 上执行 `Governance and gate regression`
时失败，暴露了与 runner 选择相关的环境差异：

- 失败步骤：`Test gate failure paths` → `scripts/test-quality.ps1` 的
  `installed app launcher prints help`。
- 直接错误：
  `installed-personal-mcp/bin/python: error while loading shared libraries:
  libpython3.11.so.1.0: cannot open shared object file: No such file or directory`，
  随后 MCP 客户端报 `MCPError: Connection closed`。
- 根因：`setup-python` 的 Linux 解释器动态链接 `libpython3.11.so.1.0`，依赖
  `LD_LIBRARY_PATH` 定位；MCP stdio 客户端只向子进程传递白名单环境变量，探针启动的
  `venv/bin/python` 因此找不到该库。托管镜像自带可用的库搜索路径，自托管镜像没有。
- 修复范围：只改探针的 `mcpServers.env`，不改变被测产品代码，也不传 `PYTHONPATH`
  （保持已安装 wheel 的隔离语义）。

同一轮 CI 的后续 job 暴露了同一根因的第二处：

- `spawn-join-agent-deepagents / ubuntu-latest / Python 3.11` 与 `3.14` 在
  `tests/test_mcp_lifecycle.py` 有 28 项失败（`McpLoadError: connect/upstream_error`、
  `MCPError: Connection closed`、部分 `TimeoutError`），日志中同样是
  `packages/infra/agent-deepagents/.venv/bin/python: error while loading shared libraries:
  libpython3.11.so.1.0`。
- 这些测试由产品 fixture 启动 MCP 服务进程，修复它们需要改 `packages/` 下的测试代码，
  因此本次改为从环境侧解决：自托管 Linux 的 `packages` job 设
  `UV_PYTHON_PREFERENCE=only-managed`，让 uv 使用可重定位的 CPython，不再依赖
  `LD_LIBRARY_PATH`。托管 runner 与 Windows 不受影响。

## External state changed outside this repository

- 为 `YanZhiwei/spawn-join` 注册了 repo 级 self-hosted runner `pipeline-spawn-join`
  （Linux/X64，标签 `spawn-join`，以 systemd 服务运行）。注册动作发生在目标虚机上，不在 Git 中。
- 仓库变量 `CI_LINUX_RUNNER` 设为 `["self-hosted","spawn-join"]`。合并本 PR 前该变量不生效。
- fork PR 审批策略由 `first_time_contributors` 改为 `all_external_contributors`，已通过
  `GET /repos/{owner}/{repo}/actions/permissions/fork-pr-contributor-approval` 复核。

## Limitations

- 本记录不包含 self-hosted runner 上的实际 CI 执行结果。真实的 `Quality Gate` 结果由本 PR
  的 Checks 提供，未合并前不能视为已验证。
- 单台 runner 一次只执行一个 job，18 个 Linux 组合会串行排队；本次不增加 runner 实例数，
  也不评估吞吐是否满足需要。
- 未验证 self-hosted runner 上 `pwsh`、`uv`、Node、PSGallery 可用性以外的环境假设；这些
  依赖由 `setup-*` Action 或虚机镜像提供，实际结果以 PR Checks 为准。
- 公开仓库使用 self-hosted runner 的残余风险未消除：fork PR 的代码仍在维护者的虚机上执行，
  收紧审批只降低自动触发的概率。本次未改为私有仓库，也未引入独立的一次性 runner。
- 本地预检 `check-pr-evidence.ps1` 需要在 `[Console]::OutputEncoding` 为 UTF-8 时运行：默认
  OEM 代码页会把 `git cat-file` 的中文输出错误解码并吞掉换行，使 `phase_id`、
  `working_directory` 等字段解析缺项。CI 的 Ubuntu 默认 UTF-8，不受此影响。
- 自托管 Linux 的 `packages` job 改用 uv 管理的 CPython，补丁版本可能与托管 runner 的
  `setup-python` 相差；这是规避 host 侧 libpython 搜索路径的代价。若在虚机为
  `_work/_tool/Python/*/x64/lib` 配置 `ldconfig`，可以删掉该分支并恢复完全一致的运行时。
