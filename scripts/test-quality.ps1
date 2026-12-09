#Requires -Version 7.0
<##
.SYNOPSIS
Exercise the real gate in an isolated fixture, including expected failures.
##>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot
$parent = if ($env:SPAWN_JOIN_TEMP_DIR) {
    (Resolve-Path -LiteralPath $env:SPAWN_JOIN_TEMP_DIR).Path
} else { [IO.Path]::GetTempPath() }
# Spaces deliberately exercise native argument handling on Windows and Linux.
$fixture = Join-Path $parent ('spawn join gate fixture ' + [guid]::NewGuid().ToString('N'))
$core = Join-Path $fixture 'packages/core/spawn-join-core'
$commonFixture = Join-Path $fixture 'packages/core/common'
$runner = Join-Path $fixture 'scripts/quality.ps1'
$probe = Join-Path $core 'tests/test_probe.py'
$assertions = 0

function Assert-GateResult {
    param([string]$Label, [string]$Check, [bool]$Success, [string]$Diagnostic,
        [string]$Distribution = 'spawn-join-core', [string]$FeatureDir)
    $before = if (Test-Path -LiteralPath $probe) { (Get-FileHash -LiteralPath $probe).Hash }
    $selection = if ($FeatureDir) { @('-FeatureDir', $FeatureDir) } else { @() }
    $output = & pwsh -NoProfile -File $runner -Package $Distribution -Check $Check @selection 2>&1
    $code = $LASTEXITCODE
    $text = $output -join [Environment]::NewLine
    if (($Success -and $code -ne 0) -or (-not $Success -and $code -ne 1) -or
        ($Diagnostic -and $text -notmatch [regex]::Escape($Diagnostic))) {
        Write-Host $text
        throw "Unexpected gate result for ${Label}: exit=$code"
    }
    if ($before -and $before -ne (Get-FileHash -LiteralPath $probe).Hash) {
        throw "Read-only check changed $probe"
    }
    $script:assertions++
    Write-Host "PASS: $Label (observed gate exit=$code)"
}

New-Item -ItemType Directory -Path $fixture | Out-Null
try {
    New-Item -ItemType Directory -Path "$fixture/scripts", "$core/src", "$core/tests",
        "$fixture/.specify/memory", "$fixture/docs/development" | Out-Null
    Copy-Item -LiteralPath "$root/pyproject.toml" -Destination "$fixture/pyproject.toml"
    Copy-Item -LiteralPath "$root/scripts/quality.ps1" -Destination $runner
    Copy-Item -LiteralPath "$root/scripts/markdown-checks.ps1", "$root/scripts/package-coverage.ps1",
        "$root/scripts/check-governance.ps1", "$root/scripts/evidence-records.ps1" -Destination "$fixture/scripts"
    Copy-Item -LiteralPath "$root/.gitignore" -Destination $fixture
    Set-Content -LiteralPath "$fixture/docs/development/quality-gates.md" -Value '# Prerequisites'

    # The governance entry point checks every registered name; only the packages
    # exercised below need sources, environments and lock files in this fixture.
    $coverageFiles = @(& git -C $root -c core.quotepath=false ls-files --cached --others --exclude-standard -- ':(glob)packages/*/*/pyproject.toml')
    if ($LASTEXITCODE -ne 0) { throw 'Could not discover fixture package manifests.' }
    foreach ($relative in ($coverageFiles + @('.github/workflows/quality.yml', '.specify/extensions/quality/quality-config.yml'))) {
        $source = Join-Path $root $relative
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { continue }
        $target = Join-Path $fixture $relative
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
        Copy-Item -LiteralPath $source -Destination $target
    }
    $originalCore = Join-Path $root 'packages/core/spawn-join-core'
    Copy-Item -LiteralPath "$originalCore/uv.lock" -Destination $core
    Copy-Item -LiteralPath "$originalCore/src/spawn_join_core" -Destination "$core/src" -Recurse
    Copy-Item -LiteralPath "$originalCore/tests/test_package.py" -Destination "$core/tests"
    $originalCommon = Join-Path $root 'packages/core/common'
    New-Item -ItemType Directory -Path "$commonFixture/src", "$commonFixture/tests" -Force | Out-Null
    foreach ($name in @('uv.lock', 'LICENSE', 'README.md', 'README.en.md')) {
        Copy-Item -LiteralPath (Join-Path $originalCommon $name) -Destination $commonFixture
    }
    Copy-Item -LiteralPath "$originalCommon/src/spawn_join_common" -Destination "$commonFixture/src" -Recurse
    Get-ChildItem -LiteralPath "$originalCommon/tests" -Filter '*.py' |
        Copy-Item -Destination "$commonFixture/tests"
    foreach ($file in @('README.md', 'AGENTS.md', '.specify/memory/constitution.md')) {
        Set-Content -LiteralPath (Join-Path $fixture $file) -Value '# Fixture'
    }
    $qualityText = Get-Content -Raw -LiteralPath $runner
    if ($qualityText -notmatch 'spawn-join-llm-model-sync') {
        throw 'quality.ps1 does not register spawn-join-llm-model-sync.'
    }
    $script:assertions++
    Write-Host 'PASS: new Distribution is registered in quality.ps1'

    if ($qualityText -notmatch 'spawn-join-agent-deepagents') {
        throw 'quality.ps1 does not register spawn-join-agent-deepagents.'
    }
    $script:assertions++
    Write-Host 'PASS: DeepAgents Distribution is registered in quality.ps1'

    & git -C $fixture init --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Could not initialize fixture Git repository.' }
    $selected = 'specs/selected'
    New-Item -ItemType Directory -Path "$fixture/$selected", "$fixture/specs/archived" -Force | Out-Null
    Set-Content -LiteralPath "$fixture/specs/archived/plan.md" -Value '[missing](absent.md)'
    Set-Content -LiteralPath "$fixture/$selected/spec.md" -Value "**Status**: Implemented`n`n## API"
    Set-Content -LiteralPath "$fixture/$selected/plan.md" -Value '[Spec](spec.md#api)'
    Set-Content -LiteralPath "$fixture/$selected/tasks.md" -Value '- [ ] T001 Pending'
    Assert-GateResult 'shared docs skip the ignored archive' docs $true ''
    Assert-GateResult 'selected Feature docs skip the ignored archive' docs $true '' -FeatureDir $selected
    Assert-GateResult 'package coverage runs through the public governance entry point' governance $true 'Package coverage:'
    Assert-GateResult 'selected Feature scope reaches governance through quality.ps1' governance $false 'unchecked items' -FeatureDir $selected
    Assert-GateResult 'selected archive reports its own broken link' docs $false 'missing link target: absent.md' -FeatureDir 'specs/archived'
    Set-Content -LiteralPath "$fixture/README.md" -Value '[missing](docs/development/quality-gates.md#gone)'
    Assert-GateResult 'shared docs reject a missing cross-file anchor' docs $false 'missing Markdown anchor: docs/development/quality-gates.md#gone'
    Set-Content -LiteralPath "$fixture/README.md" -Value '[missing](missing-target.md)'
    Assert-GateResult 'missing Markdown target propagates' docs $false 'missing link target: missing-target.md'
    Set-Content -LiteralPath "$fixture/README.md" -Value '# Fixture'
    Assert-GateResult 'clean full pipeline, including isolated wheel install' all $true ''
    Assert-GateResult 'common base and optional validation install pipelines' all $true '' 'spawn-join-common'

    $commonInit = Join-Path $commonFixture 'src/spawn_join_common/__init__.py'
    Add-Content -LiteralPath $commonInit -Value 'import pydantic'
    Assert-GateResult 'base wheel cannot import optional Pydantic' build $false `
        "No module named 'pydantic'" 'spawn-join-common'
    Copy-Item -LiteralPath "$originalCommon/src/spawn_join_common/__init__.py" -Destination $commonInit

    $commonValidation = Join-Path $commonFixture 'src/spawn_join_common/validation/__init__.py'
    Set-Content -LiteralPath $commonValidation -Value "raise RuntimeError('validation-extra-probe')`n" -NoNewline
    Assert-GateResult 'optional validation wheel import failure propagates' build $false `
        'validation-extra-probe' 'spawn-join-common'
    Set-Content -LiteralPath $commonValidation -Value "def validate_with(*args, **kwargs):`n    return None`n" -NoNewline
    Assert-GateResult 'installed validation helper must execute its operation' build $false `
        'validation-extra-success-probe' 'spawn-join-common'
    Copy-Item -LiteralPath "$originalCommon/src/spawn_join_common/validation/__init__.py" -Destination $commonValidation

    # 使用真实源码和锁文件，防止 extra 与 wheel 检查被桩替换后误报成功。
    foreach ($relative in @('core/llm-provider', 'infra/llm-provider-langchain',
            'infra/agent-deepagents', 'infra/agent-work', 'apps/personal-agent')) {
        $original = Join-Path $root "packages/$relative"
        $destination = Join-Path $fixture "packages/$relative"
        New-Item -ItemType Directory -Path "$destination/src", "$destination/tests" -Force | Out-Null
        foreach ($file in @('uv.lock', 'LICENSE', 'README.md', 'README.en.md')) {
            Copy-Item -LiteralPath (Join-Path $original $file) -Destination $destination
        }
        Get-ChildItem -LiteralPath "$original/src" -Directory |
            Copy-Item -Destination "$destination/src" -Recurse
    }
    $agentProbe = Join-Path $fixture 'packages/infra/agent-deepagents/tests/test_mcp_extra.py'
    $appName = 'spawn-join-personal-agent'
    $appDirectory = Join-Path $fixture 'packages/apps/personal-agent'
    $scheduleSource = Join-Path $appDirectory 'src/spawn_join_personal_agent/schedule.py'
    $scheduleTests = Join-Path $appDirectory 'tests/test_schedule.py'
    Copy-Item -LiteralPath "$root/packages/apps/personal-agent/tests/test_schedule.py" -Destination $scheduleTests
    $scheduleCode = Get-Content -LiteralPath $scheduleSource -Raw
    $testCode = Get-Content -LiteralPath $scheduleTests -Raw

    $refactored = $scheduleCode.Replace('if self._has_unfinished(schedule.id):',
        "has_unfinished = self._has_unfinished(schedule.id)`n        if has_unfinished:")
    $drifted = $scheduleCode.Replace('due = schedule.latest_due(current)',
        "due = schedule.latest_due(current)`n        if due is not None:`n            due = cursor")
    $withoutRegression = $testCode -replace '(?ms)^def test_tick_creates_latest_occurrence_and_counts_earlier_skipped\(.*?(?=^def )', ''
    if ($refactored -eq $scheduleCode -or $drifted -eq $scheduleCode -or $withoutRegression -eq $testCode) {
        throw 'Cannot prepare the ADR-0022 scheduling fixtures.'
    }

    Set-Content -LiteralPath $scheduleSource -Value $refactored
    Assert-GateResult 'ADR-0022 accepts a behavior-preserving schedule refactor' test $true `
        'ADR-0022 scheduling regressions passed.' $appName
    Set-Content -LiteralPath $scheduleSource -Value $drifted
    Assert-GateResult 'ADR-0022 rejects replay of an older missed occurrence' test $false `
        '::test_tick_creates_latest_occurrence_and_counts_earlier_skipped' $appName
    Set-Content -LiteralPath $scheduleSource -Value $scheduleCode

    Set-Content -LiteralPath $scheduleTests -Value $withoutRegression
    Assert-GateResult 'ADR-0022 rejects a removed test when the remaining pytest tests pass' test $false `
        'ADR-0022 regression must execute and pass: tests/test_schedule.py::test_tick_creates_latest_occurrence_and_counts_earlier_skipped' $appName
    $skippedRegression = $testCode.Replace('def test_tick_creates_latest_occurrence_and_counts_earlier_skipped(',
        "@pytest.mark.skip`ndef test_tick_creates_latest_occurrence_and_counts_earlier_skipped(")
    Set-Content -LiteralPath $scheduleTests -Value $skippedRegression
    Assert-GateResult 'ADR-0022 rejects a skipped required test' test $false `
        'ADR-0022 regression must execute and pass: tests/test_schedule.py::test_tick_creates_latest_occurrence_and_counts_earlier_skipped' $appName
    $missingAtFailure = $testCode.Replace(', (WorkStatus.FAILED, "error")', '').
        Replace('ids=["completed", "failed"]', 'ids=["completed"]')
    if ($missingAtFailure -eq $testCode) { throw 'Cannot remove the at failure case from the fixture.' }
    Set-Content -LiteralPath $scheduleTests -Value $missingAtFailure
    Assert-GateResult 'ADR-0022 requires the one-time failure case even when pytest passes' test $false `
        'ADR-0022 regression must execute and pass: tests/test_schedule.py::test_at_stays_enabled_without_redispatch_until_terminal[failed]' $appName
    Set-Content -LiteralPath $scheduleTests -Value $testCode

    Assert-GateResult 'installed app launcher prints help' build $true 'usage: personal-agent' $appName
    $brokenPersonalCall = $qualityText.Replace(
        'assert "personal-extra:call" in str(response)', 'assert False')
    if ($brokenPersonalCall -eq $qualityText) {
        throw 'quality.ps1 does not contain the personal-agent MCP call probe.'
    }
    Set-Content -LiteralPath $runner -Value $brokenPersonalCall
    Assert-GateResult 'app MCP tool call failure propagates' build $false `
        'personal-mcp-call-probe' $appName
    Copy-Item -LiteralPath "$root/scripts/quality.ps1" -Destination $runner
    $appManifest = Join-Path $fixture 'packages/apps/personal-agent/pyproject.toml'
    $originalManifest = Get-Content -Raw -LiteralPath $appManifest
    Set-Content -LiteralPath $appManifest -Value ($originalManifest.Replace(
            "$appName = ", 'missing-launcher = '))
    Assert-GateResult 'app wheel without its named launcher fails' build $false 'AssertionError: incorrect console entry point' $appName
    Set-Content -LiteralPath $appManifest -Value $originalManifest
    $appPackage = Join-Path $fixture 'packages/apps/personal-agent/src/spawn_join_personal_agent'
    # 根包仍可独立导入，使缺失 cli 模块的错误来自实际安装的启动器。
    Set-Content -LiteralPath "$appPackage/__init__.py" -Value '"""Launcher fixture."""'
    Remove-Item -LiteralPath "$appPackage/cli.py"
    $priorPythonPath = $env:PYTHONPATH
    try {
        $env:PYTHONPATH = Join-Path $root 'packages/apps/personal-agent/src'
        Assert-GateResult 'source tree cannot mask a broken installed launcher' build $false `
            "No module named 'spawn_join_personal_agent.cli'" $appName
    } finally {
        $env:PYTHONPATH = $priorPythonPath
    }
    $mcpProbe = @'
from fastmcp import Client
from langchain.mcp import MCPAdapter


def test_official_mcp_dependencies_are_installed() -> None:
    assert callable(Client) and callable(MCPAdapter)
'@
    Set-Content -LiteralPath $agentProbe -Value $mcpProbe
    Assert-GateResult 'Agent test gate installs the MCP extra' test $true '' 'spawn-join-agent-deepagents'
    Set-Content -LiteralPath $agentProbe -Value ($mcpProbe.Replace(
            'assert callable(Client) and callable(MCPAdapter)', "assert False, 'mcp-protocol-test-probe'"))
    Assert-GateResult 'MCP protocol test failures cannot be skipped' test $false `
        'mcp-protocol-test-probe' 'spawn-join-agent-deepagents'
    Set-Content -LiteralPath $agentProbe -Value $mcpProbe
    $brokenProbe = $qualityText.Replace('from langchain.mcp import MCPAdapter',
        "raise RuntimeError('mcp-extra-wheel-probe')")
    Set-Content -LiteralPath $runner -Value $brokenProbe
    Assert-GateResult 'isolated MCP wheel probe failure propagates' build $false `
        'mcp-extra-wheel-probe' 'spawn-join-agent-deepagents'
    Copy-Item -LiteralPath "$root/scripts/quality.ps1" -Destination $runner

    $brokenCall = $qualityText.Replace('assert "wheel:call" in str(response)', 'assert False')
    Set-Content -LiteralPath $runner -Value $brokenCall
    Assert-GateResult 'installed MCP tool call failure propagates' build $false `
        'mcp-wheel-call-probe' 'spawn-join-agent-deepagents'
    Copy-Item -LiteralPath "$root/scripts/quality.ps1" -Destination $runner

    $mcpTypes = Join-Path $fixture 'packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/_types.py'
    Add-Content -LiteralPath $mcpTypes -Value "raise RuntimeError('mcp-types-wheel-probe')"
    Assert-GateResult 'installed MCP namespace import failure propagates' build $false `
        'mcp-types-wheel-probe' 'spawn-join-agent-deepagents'
    Copy-Item -LiteralPath "$root/packages/infra/agent-deepagents/src/spawn_join_agent_deepagents/mcp/_types.py" `
        -Destination $mcpTypes

    Set-Content -LiteralPath $probe -Value "value=1`n" -NoNewline
    Assert-GateResult 'Black rejects bad formatting without rewriting' format $false 'would reformat'

    Set-Content -LiteralPath $probe -Value "import sys`nimport os`n`n__all__ = [`"os`", `"sys`"]`n" -NoNewline
    Assert-GateResult 'isort rejects unordered imports' format $false 'Imports are incorrectly sorted'

    Set-Content -LiteralPath $probe -Value "unknown_name`n" -NoNewline
    Assert-GateResult 'Ruff rejects undefined names' lint $false 'F821'

    Set-Content -LiteralPath $probe -Value "value: int = `"wrong`"`n" -NoNewline
    Assert-GateResult 'Pyright rejects incompatible types' type $false 'reportAssignmentType'

    Set-Content -LiteralPath $probe -Value "def test_failure() -> None:`n    assert False`n" -NoNewline
    Assert-GateResult 'pytest failure propagates' test $false 'FAILED'
    Remove-Item -LiteralPath $probe

    $init = Join-Path $core 'src/spawn_join_core/__init__.py'
    Set-Content -LiteralPath $init -Value "raise RuntimeError('wheel-import-probe')`n" -NoNewline
    Assert-GateResult 'installed wheel import failure propagates' build $false 'wheel-import-probe'
    Copy-Item -LiteralPath "$originalCore/src/spawn_join_core/__init__.py" -Destination $init

    Remove-Item -LiteralPath "$core/tests/test_package.py"
    Assert-GateResult 'zero tests are not success' test $false 'exit_code=5'

    foreach ($forbidden in @('.venv', 'uv.lock', 'build', 'dist')) {
        if (Test-Path -LiteralPath (Join-Path $fixture $forbidden)) {
            throw "Forbidden root artifact: $forbidden"
        }
    }
    Write-Host "Gate regression checks passed: $assertions scenarios; no root project artifacts."
} catch {
    Write-Error -Message $_ -ErrorAction Continue
    exit 1
} finally {
    # Only remove the exact fixture directory created above, never the supplied parent.
    Remove-Item -LiteralPath $fixture -Recurse -Force
}
# The last assertion runs an intentionally failing gate, so $LASTEXITCODE is still 1.
# GitHub appends `exit $LASTEXITCODE` to pwsh steps, so a successful run must end explicitly.
exit 0
