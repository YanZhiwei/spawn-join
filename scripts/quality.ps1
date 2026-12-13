#Requires -Version 7.0
<##
.SYNOPSIS
Run read-only quality checks using each Distribution's locked environment.

.PARAMETER FeatureDir
Include one local specs/<feature-id> directory in docs or governance checks.
##>
[CmdletBinding()]
param(
    [ValidateSet('spawn-join-core', 'spawn-join-common', 'spawn-join-llm-provider',
        'spawn-join-llm-provider-langchain', 'spawn-join-llm-channel',
        'spawn-join-llm-model-sync', 'spawn-join-agent-deepagents',
        'spawn-join-personal-agent', 'spawn-join-agent-work')]
    [string]$Package,

    [ValidateSet('all', 'format', 'lint', 'type', 'test', 'build', 'docs', 'governance', 'static', 'structure')]
    [string]$Check = 'all',

    [ValidateNotNullOrEmpty()]
    [string]$FeatureDir
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'markdown-checks.ps1')
$config = Join-Path $root 'pyproject.toml'
$packages = [ordered]@{
    'spawn-join-core' = @{
        Path = 'packages/core/spawn-join-core'
        Import = 'spawn_join_core'
        Build = @('spawn-join-core')
    }
    'spawn-join-common' = @{
        Path = 'packages/core/common'
        Import = 'spawn_join_common'
        Build = @('spawn-join-common')
    }
    'spawn-join-llm-provider' = @{
        Path = 'packages/core/llm-provider'
        Import = 'spawn_join_llm_provider'
        Build = @('spawn-join-core', 'spawn-join-common', 'spawn-join-llm-provider')
    }
    'spawn-join-llm-provider-langchain' = @{
        Path = 'packages/infra/llm-provider-langchain'
        Import = 'spawn_join_llm_provider_langchain'
        Build = @('spawn-join-core', 'spawn-join-common', 'spawn-join-llm-provider',
            'spawn-join-llm-provider-langchain')
    }
    'spawn-join-llm-channel' = @{
        Path = 'packages/infra/llm-channel'
        Import = 'spawn_join_llm_channel'
        Build = @('spawn-join-core', 'spawn-join-common', 'spawn-join-llm-provider',
            'spawn-join-llm-channel')
    }
    'spawn-join-llm-model-sync' = @{
        Path = 'packages/infra/llm-model-sync'
        Import = 'spawn_join_llm_model_sync'
        Build = @('spawn-join-core', 'spawn-join-common', 'spawn-join-llm-provider',
            'spawn-join-llm-model-sync')
    }
    'spawn-join-agent-deepagents' = @{
        Path = 'packages/infra/agent-deepagents'
        Import = 'spawn_join_agent_deepagents'
        Build = @('spawn-join-core', 'spawn-join-common', 'spawn-join-llm-provider',
            'spawn-join-llm-provider-langchain', 'spawn-join-agent-deepagents')
    }
    'spawn-join-agent-work' = @{
        Path = 'packages/infra/agent-work'
        Import = 'spawn_join_agent_work'
        Build = @('spawn-join-agent-work')
    }
    'spawn-join-personal-agent' = @{
        Path = 'packages/apps/personal-agent'
        Import = 'spawn_join_personal_agent'
        Build = @('spawn-join-core', 'spawn-join-common', 'spawn-join-llm-provider',
            'spawn-join-llm-provider-langchain', 'spawn-join-agent-deepagents',
            'spawn-join-agent-work', 'spawn-join-personal-agent')
    }
}

function Invoke-Checked {
    param([string]$Command, [string[]]$Arguments)
    Write-Host "> $Command $($Arguments -join ' ')"
    & $Command @Arguments
    $code = $LASTEXITCODE
    Write-Host "exit_code=$code"
    if ($code -ne 0) {
        throw "Command failed (exit $code): $Command $($Arguments -join ' ')"
    }
}

function Invoke-PersonalAgentTests {
    param([string[]]$Arguments)

    $report = [IO.Path]::GetTempFileName()
    try {
        Invoke-Checked 'uv' ($Arguments + @("--junitxml=$report"))
        [xml]$results = Get-Content -LiteralPath $report -Raw -Encoding utf8
        $required = @(
            'test_tick_creates_latest_occurrence_and_counts_earlier_skipped',
            'test_tick_is_idempotent_across_restart_and_coalesces_after_overlap',
            'test_at_stays_enabled_without_redispatch_until_terminal[completed]',
            'test_at_stays_enabled_without_redispatch_until_terminal[failed]'
        )
        foreach ($test in $required) {
            $cases = $results.SelectNodes("//testcase[@name='$test']")
            if ($cases.Count -ne 1 -or $cases[0].GetAttribute('classname') -cnotmatch '(?:^|\.)test_schedule$' -or
                $cases[0].SelectSingleNode('failure|error|skipped')) {
                throw "ADR-0022 regression must execute and pass: tests/test_schedule.py::$test"
            }
        }
        Write-Host 'ADR-0022 scheduling regressions passed.'
    } finally {
        Remove-Item -LiteralPath $report -Force
    }
}

function Get-VenvPython {
    param([string]$Directory)
    $relative = if ($IsWindows) { 'Scripts/python.exe' } else { 'bin/python' }
    return Join-Path $Directory $relative
}

function Test-Documentation {
    foreach ($required in @('README.md', 'AGENTS.md', '.specify/memory/constitution.md')) {
        if (-not (Test-Path -LiteralPath (Join-Path $root $required) -PathType Leaf)) {
            throw "Missing required document: $required"
        }
    }
    $featurePath = Resolve-LocalFeatureDirectory $root $FeatureDir
    $issues = @(Get-MarkdownIssues -Root $root -FeaturePath $featurePath -CheckWhitespace)
    foreach ($issue in $issues) { Write-Host "ERROR: $issue" }
    if ($issues.Count) { throw "Documentation checks found $($issues.Count) issue(s)." }
    Invoke-Checked 'git' @('diff', '--check')
}

function Copy-BuildSource {
    param([string]$Source, [string]$Destination)
    New-Item -ItemType Directory -Path $Destination | Out-Null
    foreach ($entry in Get-ChildItem -LiteralPath $Source -Force) {
        if ($entry.Name -in @('.venv', 'build', 'dist', '__pycache__',
                '.pytest_cache', '.ruff_cache', '.mypy_cache') -or
            $entry.Name -like '*.egg-info') { continue }
        $target = Join-Path $Destination $entry.Name
        if ($entry.PSIsContainer) {
            Copy-BuildSource $entry.FullName $target
        } else {
            Copy-Item -LiteralPath $entry.FullName -Destination $target
        }
    }
}

function Test-CommonInstallVariants {
    param([string]$Directory, [string]$Python, [string]$BasePython, [string]$Wheel)
    $baseProbe = @'
import importlib.util
from importlib import metadata
from importlib.resources import files
from spawn_join_common import FieldReader
assert importlib.util.find_spec("pydantic") is None, "common base installed Pydantic"
assert not any(
    item.metadata["Name"].startswith("spawn-join-")
    and item.metadata["Name"] != "spawn-join-common"
    for item in metadata.distributions()
), "common base installed a domain package"
assert (files("spawn_join_common") / "py.typed").is_file(), "base wheel lacks py.typed"
assert FieldReader().as_int(3, "count") == 3
try:
    FieldReader().as_int(True, "count")
except ValueError as exc:
    assert str(exc) == "count: must be an integer"
else:
    raise AssertionError("common base accepted bool as int")
'@
    Invoke-Checked $BasePython @('-I', '-c', $baseProbe)

    $requirements = Join-Path $Directory 'validation-requirements.txt'
    Invoke-Checked 'uv' @('export', '--locked', '--directory', $packages['spawn-join-common'].Path,
        '--extra', 'validation', '--no-dev', '--no-emit-project', '--no-emit-package',
        'spawn-join-common', '--format', 'requirements-txt', '--output-file', $requirements)
    $extraDirectory = Join-Path $Directory 'installed-validation'
    Invoke-Checked 'uv' @('venv', '--python', $Python, $extraDirectory)
    $extraPython = Get-VenvPython $extraDirectory
    Invoke-Checked 'uv' @('pip', 'install', '--python', $extraPython,
        '--no-deps', '-r', $requirements, "$Wheel[validation]")
    Invoke-Checked 'uv' @('pip', 'check', '--python', $extraPython)
    $extraProbe = @'
from importlib import metadata
from pydantic import TypeAdapter, ValidationError
from spawn_join_common.validation import validate_with
assert not any(
    item.metadata["Name"].startswith("spawn-join-")
    and item.metadata["Name"] != "spawn-join-common"
    for item in metadata.distributions()
), "validation extra installed a domain package"
assert validate_with(
    lambda: 3, error=RuntimeError, message=lambda exc: "unexpected"
) == 3, "validation-extra-success-probe"
def invalid_input():
    return TypeAdapter(int).validate_python("invalid-install-probe")
try:
    validate_with(
        invalid_input, error=RuntimeError, message=lambda exc: "count: invalid"
    )
except RuntimeError as exc:
    assert str(exc) == "count: invalid"
    assert isinstance(exc.__cause__, ValidationError)
else:
    raise AssertionError("validation extra did not convert the original error")
'@
    Invoke-Checked $extraPython @('-I', '-c', $extraProbe)
}

function Test-AgentInstallVariants {
    param([string]$Directory, [string]$Python, [string]$BasePython, [string[]]$Wheels)
    $baseProbe = @'
import asyncio
import importlib.util
import sys
import spawn_join_agent_deepagents
from spawn_join_agent_deepagents.mcp import McpConfigurationError, McpLoadReport, McpTools, open_mcp_tools
assert McpTools((), {"empty": ()}, McpLoadReport("ready", (), 0)).tools_for("empty") == ()
assert importlib.util.find_spec("fastmcp") is None, "base wheel installed FastMCP"
assert importlib.util.find_spec("mcp") is None, "base wheel installed MCP"
assert not any(
    name == "fastmcp" or name.startswith("fastmcp.")
    or name == "mcp" or name.startswith("mcp.")
    for name in sys.modules
), "root import loaded optional MCP SDKs"
async def missing_extra():
    async with open_mcp_tools("not-read-without-extra.json"):
        raise AssertionError("base wheel opened MCP without its extra")
try:
    asyncio.run(missing_extra())
except McpConfigurationError as exc:
    assert "install spawn-join-agent-deepagents[mcp]" in str(exc)
    assert isinstance(exc.__cause__, ModuleNotFoundError)
else:
    raise AssertionError("base wheel did not report the missing extra")
'@
    Invoke-Checked $BasePython @('-I', '-c', $baseProbe)

    $requirements = Join-Path $Directory 'mcp-requirements.txt'
    $export = @('export', '--locked', '--directory', $packages['spawn-join-agent-deepagents'].Path,
        '--extra', 'mcp', '--no-dev', '--no-emit-project', '--format', 'requirements-txt',
        '--output-file', $requirements)
    foreach ($localName in $packages.Keys) {
        $export += @('--no-emit-package', $localName)
    }
    Invoke-Checked 'uv' $export
    $extraDirectory = Join-Path $Directory 'installed-mcp'
    Invoke-Checked 'uv' @('venv', '--python', $Python, $extraDirectory)
    $extraPython = Get-VenvPython $extraDirectory
    Invoke-Checked 'uv' (@('pip', 'install', '--python', $extraPython,
            '--no-deps', '-r', $requirements) + $Wheels)
    Invoke-Checked 'uv' @('pip', 'check', '--python', $extraPython)
    $extraProbe = @'
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from fastmcp import Client
from fastmcp.client.group import ClientGroup
from fastmcp.mcp_config import MCPConfig
from langchain.mcp import MCPAdapter
from spawn_join_common import FieldReader
from spawn_join_agent_deepagents.mcp import McpLoadReport, McpTools, open_mcp_tools
assert McpTools((), {"empty": ()}, McpLoadReport("ready", (), 0)).tools_for("empty") == ()
assert MCPConfig.from_dict({"mcpServers": {}}).mcpServers == {}
assert FieldReader().as_int(3, "count") == 3
assert all(callable(item) for item in (Client, ClientGroup, MCPAdapter))

def process_alive(pid):
    if sys.platform == "win32":
        output = subprocess.check_output(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
        return f'"{pid}"'.encode() in output
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True

async def read_port(path):
    async with asyncio.timeout(30):
        while True:
            try:
                value = await asyncio.to_thread(path.read_text, encoding="utf-8")
            except FileNotFoundError:
                value = ""
            if value.endswith("\n"):
                return int(value)
            await asyncio.sleep(0.02)

async def call_installed_tools():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        server = root / "server.py"
        server.write_text(
            "import asyncio, os, socket, sys\n"
            "from pathlib import Path\n"
            "from fastmcp import FastMCP\n"
            "name, root = sys.argv[1], Path(sys.argv[2])\n"
            "(root / (name + '.pid')).write_text(str(os.getpid()), encoding='utf-8')\n"
            "server = FastMCP(name)\n"
            "@server.tool()\n"
            "def echo(value: str) -> str: return name + ':' + value\n"
            "if name == 'remote':\n"
            "    with socket.socket() as listener:\n"
            "        listener.bind(('127.0.0.1', 0))\n"
            "        listener.listen()\n"
            "        port = listener.getsockname()[1]\n"
            "        (root / 'port').write_text(str(port) + '\\n', encoding='utf-8')\n"
            "        asyncio.run(server.run_http_async(host='127.0.0.1', port=port, sockets=[listener], show_banner=False))\n"
            "else:\n"
            "    server.run(transport='stdio', show_banner=False)\n",
            encoding="utf-8",
        )
        remote = await asyncio.create_subprocess_exec(sys.executable, str(server), "remote", str(root))
        try:
            url = f"http://127.0.0.1:{await read_port(root / 'port')}/mcp"
            path = root / "mcp.json"
            path.write_text(json.dumps({"mcpServers": {
                "wheel": {"command": sys.executable, "args": [str(server), "wheel", str(root)]},
                "remote": {"url": url},
                "unavailable": {"command": sys.executable, "args": ["-c", "raise SystemExit(1)"]}
            }, "spawnJoin": {"optionalServers": ["unavailable"]}}), encoding="utf-8")
            async with Client(url) as host:
                async with open_mcp_tools(path) as tools:
                    assert tools.report.status == "degraded" and tools.report.tool_count == 2
                    assert [row.status for row in tools.report.servers] == ["loaded", "loaded", "failed"]
                    assert tuple(tools.failures) == ("unavailable",)
                    response = await tools.tools_for("supervisor")[0].ainvoke({"value": "call"})
                    assert "wheel:call" in str(response), "mcp-wheel-call-probe"
                    response = await tools.tools_for("supervisor")[1].ainvoke({"value": "http"})
                    assert "remote:http" in str(response), "mcp-wheel-http-probe"
                    pid = int(await asyncio.to_thread((root / "wheel.pid").read_text))
                async with asyncio.timeout(30):
                    while await asyncio.to_thread(process_alive, pid):
                        await asyncio.sleep(0.05)
                assert remote.returncode is None, "helper stopped the host HTTP process"
                assert "remote:after" in str(await host.call_tool("echo", {"value": "after"}))
        finally:
            if remote.returncode is None:
                remote.terminate()
            await remote.wait()

asyncio.run(call_installed_tools())
'@
    Invoke-Checked $extraPython @('-I', '-c', $extraProbe)
}

function Test-PersonalAgentInstallVariants {
    param([string]$Directory, [string]$Python, [string]$BasePython, [string[]]$Wheels)
    $baseProbe = @'
import importlib.util
from importlib.metadata import distribution
from spawn_join_personal_agent import main
assert callable(main)
assert distribution("spawn-join-personal-agent").metadata["Name"] == "spawn-join-personal-agent"
assert importlib.util.find_spec("fastmcp") is None, "base wheel installed FastMCP"
assert importlib.util.find_spec("mcp") is None, "base wheel installed MCP"
'@
    Invoke-Checked $BasePython @('-I', '-c', $baseProbe)

    $requirements = Join-Path $Directory 'personal-mcp-requirements.txt'
    $export = @('export', '--locked', '--directory', $packages['spawn-join-personal-agent'].Path,
        '--extra', 'mcp', '--no-dev', '--no-emit-project', '--format', 'requirements-txt',
        '--output-file', $requirements)
    foreach ($localName in $packages.Keys) {
        $export += @('--no-emit-package', $localName)
    }
    Invoke-Checked 'uv' $export
    $extraDirectory = Join-Path $Directory 'installed-personal-mcp'
    Invoke-Checked 'uv' @('venv', '--python', $Python, $extraDirectory)
    $extraPython = Get-VenvPython $extraDirectory
    Invoke-Checked 'uv' (@('pip', 'install', '--python', $extraPython,
            '--no-deps', '-r', $requirements) + $Wheels)
    Invoke-Checked 'uv' @('pip', 'check', '--python', $extraPython)
    $extraProbe = @'
import asyncio
import json
import os
import sys
import tempfile
from importlib.metadata import distribution
from pathlib import Path

from fastmcp import Client
from langchain.mcp import MCPAdapter

from spawn_join_personal_agent.mcp_host import (
    approval_policy_for_mcp,
    open_mcp,
    supervisor_tools,
    tool_names,
)

assert callable(Client) and callable(MCPAdapter)
metadata = distribution("spawn-join-personal-agent").metadata
assert metadata["Name"] == "spawn-join-personal-agent"
assert "mcp" in (metadata.get_all("Provides-Extra") or ())

async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        server = root / "server.py"
        server.write_text(
            "from fastmcp import FastMCP\n"
            "server = FastMCP('personal-extra')\n"
            "@server.tool()\n"
            "def echo(value: str) -> str: return 'personal-extra:' + value\n"
            "server.run(transport='stdio', show_banner=False)\n",
            encoding="utf-8",
        )
        config = root / "mcp.json"
        # 客户端只把这里列出的环境变量传给子进程。venv 复用共享库解释器时，
        # 缺 LD_LIBRARY_PATH 会让子进程在自托管 runner 上直接启动失败。
        passthrough = ("HOME", "PATH", "USER", "LD_LIBRARY_PATH")
        server_env = {n: os.environ[n] for n in passthrough if n in os.environ}
        config.write_text(json.dumps({"mcpServers": {"local": {
            "command": sys.executable,
            "args": [str(server)],
            "env": server_env,
        }}}), encoding="utf-8")
        async with open_mcp(config) as tools:
            assert tools.report.status == "ready"
            names = tool_names(tools)
            assert len(names) == 1 and names[0].endswith("echo"), names
            policy = approval_policy_for_mcp(tools)
            assert policy[names[0]] is True
            response = await supervisor_tools(tools)[0].ainvoke({"value": "call"})
            assert "personal-extra:call" in str(response), "personal-mcp-call-probe"

asyncio.run(main())
'@
    Invoke-Checked $extraPython @('-I', '-c', $extraProbe)
}

function Test-DistributionBuild {
    param([string]$Name, [string]$Python)
    $parent = if ($env:SPAWN_JOIN_TEMP_DIR) {
        (Resolve-Path -LiteralPath $env:SPAWN_JOIN_TEMP_DIR).Path
    } else { [IO.Path]::GetTempPath() }
    $temporary = Join-Path $parent ('spawn-join-quality-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temporary | Out-Null
    try {
        $wheels = @()
        foreach ($buildName in $packages[$Name].Build) {
            $staging = Join-Path $temporary "staging/$buildName"
            $artifacts = Join-Path $temporary "artifacts/$buildName"
            Copy-BuildSource (Join-Path $root $packages[$buildName].Path) $staging
            Invoke-Checked 'uv' @('build', '--no-sources', '--python', $Python,
                $staging, '--out-dir', $artifacts)
            $builtWheels = @(Get-ChildItem -LiteralPath $artifacts -Filter '*.whl')
            $sdists = @(Get-ChildItem -LiteralPath $artifacts -Filter '*.tar.gz')
            if ($builtWheels.Count -ne 1 -or $sdists.Count -ne 1) {
                throw "Expected one wheel and one sdist for $buildName"
            }
            $wheels += $builtWheels[0].FullName
        }

        $requirements = Join-Path $temporary 'runtime-requirements.txt'
        $export = @('export', '--locked', '--directory', $packages[$Name].Path,
            '--no-dev', '--no-emit-project', '--format', 'requirements-txt',
            '--output-file', $requirements)
        foreach ($localName in $packages.Keys) {
            $export += @('--no-emit-package', $localName)
        }
        Invoke-Checked 'uv' $export
        $venv = Join-Path $temporary 'installed'
        Invoke-Checked 'uv' @('venv', '--python', $Python, $venv)
        $installedPython = Get-VenvPython $venv
        Invoke-Checked 'uv' (@('pip', 'install', '--python', $installedPython,
                '--no-deps', '-r', $requirements) + $wheels)
        Invoke-Checked 'uv' @('pip', 'check', '--python', $installedPython)
        $importName = $packages[$Name].Import
        Invoke-Checked $installedPython @('-I', '-c',
            "import importlib; importlib.import_module('$importName')")
        if ($Name -eq 'spawn-join-personal-agent') {
            $identityProbe = @'
import os
import subprocess
import sys
from importlib.metadata import distribution
from importlib.resources import files
from pathlib import Path

name, package = sys.argv[1:]
dist = distribution(name)
assert dist.metadata["Name"] == name, "incorrect distribution name"
entries = dist.entry_points.select(group="console_scripts", name=name)
assert [ep.value for ep in entries] == [f"{package}.cli:main"], "incorrect console entry point"
assert (files(package) / "py.typed").is_file(), "missing py.typed"
launcher = Path(sys.executable).with_name(name + (".exe" if os.name == "nt" else ""))
# 生成的启动器会再开解释器，父进程的 -I 不会传给它。
env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}}
subprocess.run([launcher, "--help"], check=True, env=env, cwd=launcher.parent)
'@
            Invoke-Checked $installedPython @('-I', '-c', $identityProbe, $Name, $importName)
            Test-PersonalAgentInstallVariants -Directory $temporary -Python $Python `
                -BasePython $installedPython -Wheels $wheels
        }
        if ($Name -eq 'spawn-join-common') {
            Test-CommonInstallVariants -Directory $temporary -Python $Python `
                -BasePython $installedPython -Wheel $wheels[0]
        }
        if ($Name -eq 'spawn-join-agent-deepagents') {
            Test-AgentInstallVariants -Directory $temporary -Python $Python `
                -BasePython $installedPython -Wheels $wheels
        }
    } finally {
        # This exact unique directory is created and owned by this invocation only.
        Remove-Item -LiteralPath $temporary -Recurse -Force
    }
}

Push-Location $root
try {
    if ($FeatureDir -and $Check -notin @('all', 'docs', 'governance')) {
        throw '-FeatureDir applies to docs, governance or all.'
    }
    # Governance and static analysis are repository-level; package-scoped runs skip them.
    $runGovernance = $Check -eq 'governance' -or ($Check -eq 'all' -and -not $Package)
    $runStatic = $Check -eq 'static' -or ($Check -eq 'all' -and -not $Package)
    $runStructure = $Check -eq 'structure' -or ($Check -eq 'all' -and -not $Package)
    if ($runGovernance) {
        $arguments = @('-NoProfile', '-File',
            (Join-Path $root 'scripts/check-governance.ps1'), '-Root', $root)
        if ($FeatureDir) { $arguments += @('-FeatureDir', $FeatureDir) }
        Invoke-Checked 'pwsh' $arguments
    }
    if ($runStatic) {
        Invoke-Checked 'pwsh' @('-NoProfile', '-File',
            (Join-Path $root 'scripts/check-static.ps1'), '-Root', $root)
    }
    if ($runStructure) {
        Invoke-Checked 'pwsh' @('-NoProfile', '-File',
            (Join-Path $root 'scripts/check-structure.ps1'), '-Root', $root)
    }
    if ($Check -in @('all', 'docs')) { Test-Documentation }
    if ($Check -notin @('docs', 'governance', 'static', 'structure')) {
        Get-Command uv -ErrorAction Stop | Out-Null
        if ($Check -in @('all', 'type')) {
            Get-Command node -ErrorAction Stop | Out-Null
            $nodeVersion = & node --version
            if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v(\d+)\.' -or
                [int]$Matches[1] -lt 22) { throw 'Node 22+ is required for Pyright.' }
        }
        $names = if ($Package) { @($Package) } else { @($packages.Keys) }
        foreach ($name in $names) {
            $directory = Join-Path $root $packages[$name].Path
            $source = Join-Path $directory 'src'
            $tests = Join-Path $directory 'tests'
            Write-Host "Checking $name ($Check)"
            Invoke-Checked 'uv' @('lock', '--check', '--directory', $directory)
            $sync = @('sync', '--locked', '--directory', $directory)
            if ($name -eq 'spawn-join-agent-deepagents') { $sync += @('--extra', 'mcp') }
            Invoke-Checked 'uv' $sync
            $run = @('run', '--locked', '--no-sync', '--directory', $directory)
            if ($Check -in @('all', 'format')) {
                Invoke-Checked 'uv' ($run + @('black', '--check', '--config',
                        $config, $source, $tests))
                Invoke-Checked 'uv' ($run + @('isort', '--check-only',
                        '--settings-path', $config, $source, $tests))
            }
            if ($Check -in @('all', 'lint')) {
                Invoke-Checked 'uv' ($run + @('ruff', 'check', '--config',
                        $config, $source, $tests))
            }
            $python = Get-VenvPython (Join-Path $directory '.venv')
            if ($Check -in @('all', 'type')) {
                Invoke-Checked 'uv' ($run + @('pyright', '--project', $config,
                        '--pythonpath', $python, $source, $tests))
            }
            if ($Check -in @('all', 'test')) {
                $testArguments = @('-c', $config, $tests, '-q')
                if ($name -eq 'spawn-join-personal-agent') {
                    Invoke-PersonalAgentTests ($run + @('python', '-m', 'pytest') + $testArguments)
                } else {
                    Invoke-Checked 'uv' ($run + @('pytest') + $testArguments)
                }
            }
            if ($Check -in @('all', 'build')) {
                Test-DistributionBuild $name $python
            }
        }
    }
    Write-Host 'Quality checks passed for the requested scope.'
} catch {
    Write-Error -Message $_ -ErrorAction Continue
    exit 1
} finally {
    Pop-Location
}
