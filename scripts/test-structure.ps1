#Requires -Version 7.0
<##
.SYNOPSIS
Exercise scripts/check-structure.ps1 against isolated fixtures, including expected failures.
##>
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot
$check = Join-Path $root 'scripts/check-structure.ps1'
$parent = if ($env:SPAWN_JOIN_TEMP_DIR) {
    (Resolve-Path -LiteralPath $env:SPAWN_JOIN_TEMP_DIR).Path
} else { [IO.Path]::GetTempPath() }
$fixture = Join-Path $parent ('spawn join structure fixture ' + [guid]::NewGuid().ToString('N'))
$assertions = 0

function Write-FixtureFile {
    param([string]$Path, [string]$Content)
    $directory = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $directory)) {
        New-Item -ItemType Directory -Path $directory -Force | Out-Null
    }
    Set-Content -LiteralPath $Path -Value $Content -NoNewline
}

function Reset-Fixture {
    & git -C $fixture reset --hard -q HEAD
    & git -C $fixture clean -fdq
}

function Test-StructureResult {
    param([string]$Label, [bool]$Success, [string]$Diagnostic)
    $output = & pwsh -NoProfile -File $check -Root $fixture 2>&1
    $code = $LASTEXITCODE
    $text = $output -join [Environment]::NewLine
    $missing = $Diagnostic -and -not $text.Contains($Diagnostic)
    if (($Success -and $code -ne 0) -or (-not $Success -and $code -ne 1) -or $missing) {
        Write-Host $text
        throw "Unexpected structure result for ${Label}: exit=$code"
    }
    $script:assertions++
    Write-Host "PASS: $Label (observed exit=$code)"
}

$manifest = @'
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "spawn-join-demo"
version = "0.0.1.dev0"
readme = "README.md"
license = "LicenseRef-Proprietary"
license-files = ["LICENSE"]
requires-python = ">=3.11"
dependencies = []

[dependency-groups]
dev = ["pytest>=9.1.1,<10"]

[tool.setuptools.packages.find]
where = ["src"]
'@
$contract = @'
{
  "agentsMaxBytes": 1000,
  "packages": {
    "spawn-join-demo": {
      "path": "packages/core/demo",
      "internal": [],
      "external": []
    }
  }
}
'@
$readme = "# Demo`n`n[简体中文](README.md) | [English](README.en.md)`n"

New-Item -ItemType Directory -Path $fixture | Out-Null
try {
    & git -C $fixture init -q
    Write-FixtureFile (Join-Path $fixture 'scripts/structure-contract.json') $contract
    Write-FixtureFile (Join-Path $fixture 'pyproject.toml') "[tool.black]`nline-length = 88`n"
    Write-FixtureFile (Join-Path $fixture 'AGENTS.md') "# Agent`n"
    Write-FixtureFile (Join-Path $fixture 'README.md') $readme
    Write-FixtureFile (Join-Path $fixture 'README.en.md') $readme
    $package = Join-Path $fixture 'packages/core/demo'
    Write-FixtureFile (Join-Path $package 'pyproject.toml') $manifest
    Write-FixtureFile (Join-Path $package 'README.md') $readme
    Write-FixtureFile (Join-Path $package 'README.en.md') $readme
    Write-FixtureFile (Join-Path $package 'LICENSE') 'Proprietary'
    Write-FixtureFile (Join-Path $package 'src/spawn_join_demo/__init__.py') `
        "__version__ = `"0.0.1.dev0`"`n__all__ = [`"__version__`"]`n"
    Write-FixtureFile (Join-Path $package 'src/spawn_join_demo/py.typed') ''
    Write-FixtureFile (Join-Path $package 'tests/test_demo.py') "def test_ok() -> None:`n    assert True`n"
    & git -C $fixture add -A
    & git -C $fixture -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm initial

    Test-StructureResult 'valid structure' $true ''

    Remove-Item -LiteralPath (Join-Path $package 'README.en.md')
    Test-StructureResult 'missing English README' $false 'missing bilingual counterpart README.en.md'
    Reset-Fixture

    Write-FixtureFile (Join-Path $package 'src/spawn_join_demo/__init__.py') "__version__ = `"0.0.1.dev0`"`n"
    Test-StructureResult 'implicit public exports' $false 'public __init__.py must declare __all__ explicitly'
    Reset-Fixture

    Remove-Item -LiteralPath (Join-Path $package 'src/spawn_join_demo/py.typed')
    Test-StructureResult 'missing py.typed' $false 'missing src/spawn_join_demo/py.typed'
    Reset-Fixture

    Write-FixtureFile (Join-Path $package 'pyproject.toml') ($manifest -replace 'dependencies = \[\]', 'dependencies = ["spawn-join-core>=0"]')
    Test-StructureResult 'forbidden internal dependency' $false 'runtime dependency is outside the contract: spawn-join-core'
    Reset-Fixture

    Write-FixtureFile (Join-Path $package 'pyproject.toml') ($manifest -replace 'dependencies = \[\]', 'dependencies = ["requests>=2"]')
    Test-StructureResult 'forbidden external dependency' $false 'runtime dependency is outside the contract: requests'
    Reset-Fixture

    Write-FixtureFile (Join-Path $fixture 'pyproject.toml') "[project]`nname = `"root`"`n"
    Test-StructureResult 'root Python project' $false 'root tool-only manifest must not contain [project]'
    Reset-Fixture

    Write-FixtureFile (Join-Path $package 'dist/demo.whl') 'artifact'
    & git -C $fixture add -A
    Test-StructureResult 'tracked build artifact' $false 'generated environment, cache, build artifact or secret'
    Reset-Fixture

    Write-FixtureFile (Join-Path $fixture 'AGENTS.md') ('# Agent' + ('x' * 1100))
    Test-StructureResult 'agent context budget' $false 'agent entry point exceeds its context budget'
    Reset-Fixture

    Write-Output "Structure regression assertions passed: $assertions"
} finally {
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
}
