#Requires -Version 7.0
<##
.SYNOPSIS
Validate repository structure, dependency direction and README contracts.

.DESCRIPTION
The rules live in scripts/structure-contract.json and in executable checks, not in prose.
Only PowerShell and Git are required; package virtual environments are not used.

.PARAMETER Root
Repository root. Defaults to the parent directory of this script.
##>
[CmdletBinding()]
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot)
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$rootPath = [IO.Path]::GetFullPath($Root)
$issues = [System.Collections.Generic.List[string]]::new()

function Add-Issue {
    param([string]$Path, [string]$Message)
    $script:issues.Add("${Path}: $Message")
}

function Read-Text {
    param([string]$Path)
    $text = Get-Content -LiteralPath $Path -Raw -ErrorAction Stop
    if ($null -eq $text) { return '' }
    return $text
}

function Get-TomlScalar {
    param([string]$Text, [string]$Key)
    $match = [regex]::Match($Text, "(?m)^$([regex]::Escape($Key))\s*=\s*`"([^`"]*)`"")
    if ($match.Success) { return $match.Groups[1].Value }
    return ''
}

function Get-TomlSection {
    param([string]$Text, [string]$Name)
    $pattern = "(?ms)^\[$([regex]::Escape($Name))\]\s*\r?\n(.*?)(?=^\[|\z)"
    $match = [regex]::Match($Text, $pattern)
    if ($match.Success) { return $match.Groups[1].Value }
    return ''
}

function Get-TomlArray {
    param([string]$Text, [string]$Key)
    $match = [regex]::Match($Text, "(?m)^$([regex]::Escape($Key))\s*=\s*")
    if (-not $match.Success) { return @() }
    $start = $match.Index + $match.Length
    $index = $start
    while ($index -lt $Text.Length -and $Text[$index] -match '\s') { $index++ }
    if ($index -ge $Text.Length -or $Text[$index] -ne '[') { return @() }
    $depth = 0
    $inString = $false
    $escaped = $false
    $end = -1
    for ($cursor = $index; $cursor -lt $Text.Length; $cursor++) {
        $char = $Text[$cursor]
        if ($inString) {
            if ($escaped) { $escaped = $false; continue }
            if ($char -eq '\') { $escaped = $true; continue }
            if ($char -eq '"') { $inString = $false }
            continue
        }
        if ($char -eq '"') { $inString = $true; continue }
        if ($char -eq '[') { $depth++; continue }
        if ($char -eq ']') {
            $depth--
            if ($depth -eq 0) { $end = $cursor; break }
        }
    }
    if ($end -lt 0) { throw "Unterminated TOML array for key: $Key" }
    $content = $Text.Substring($index + 1, $end - $index - 1)
    return @([regex]::Matches($content, '"([^"]+)"') | ForEach-Object { $_.Groups[1].Value })
}

function Get-RequirementName {
    param([string]$Requirement)
    $name = ($Requirement.Trim() -split '[<>=!~;\[\s]')[0]
    return $name.ToLowerInvariant()
}

function Test-AllowedDependencies {
    param(
        [string]$Name,
        [string[]]$Requirements,
        [string[]]$Internal,
        [string[]]$External,
        [string]$Kind
    )
    foreach ($requirement in $Requirements) {
        $dependency = Get-RequirementName $requirement
        if (-not $dependency) { continue }
        if ($dependency.StartsWith('spawn-join-')) {
            if ($dependency -cnotin $Internal) {
                Add-Issue $Name "$Kind dependency is outside the contract: $dependency"
            }
        } elseif ($dependency -cnotin $External) {
            Add-Issue $Name "$Kind dependency is outside the contract: $dependency"
        }
    }
}

Push-Location $rootPath
try {
    & git -C $rootPath rev-parse --is-inside-work-tree *> $null
    if ($LASTEXITCODE -ne 0) { throw "Not a Git repository: $rootPath" }
    $contractPath = Join-Path $rootPath 'scripts/structure-contract.json'
    if (-not (Test-Path -LiteralPath $contractPath -PathType Leaf)) {
        throw 'Missing scripts/structure-contract.json'
    }
    $contract = Read-Text $contractPath | ConvertFrom-Json -AsHashtable
    $files = @(& git -C $rootPath ls-files --cached --others --exclude-standard)
    if ($LASTEXITCODE -ne 0) { throw 'git ls-files failed' }
    $fileSet = @{}
    foreach ($file in $files) { $fileSet[$file] = $true }

    $manifests = @($files | Where-Object {
            $_ -match '^packages/(core|infra|apps)/[^/]+/pyproject\.toml$'
        } | Sort-Object)
    $seen = @{}
    foreach ($manifest in $manifests) {
        $manifestPath = Join-Path $rootPath $manifest
        if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { continue }
        $text = Read-Text $manifestPath
        $project = Get-TomlSection $text 'project'
        $name = Get-TomlScalar $project 'name'
        if (-not $name) {
            Add-Issue $manifest 'missing [project].name'
            continue
        }
        $seen[$name] = $manifest
        if ($name -cnotmatch '^spawn-join-[a-z0-9]+(-[a-z0-9]+)*$') {
            Add-Issue $manifest "distribution name must be lower-case hyphenated spawn-join-*: $name"
        }
        if (-not $contract.packages.ContainsKey($name)) {
            Add-Issue $manifest 'package is not registered in scripts/structure-contract.json'
            continue
        }
        $rule = $contract.packages[$name]
        if ($manifest -cne "$($rule.path)/pyproject.toml") {
            Add-Issue $manifest "contract path is $($rule.path)/pyproject.toml"
        }
        $directory = Join-Path $rootPath (Split-Path -Parent $manifest)
        $import = $name.Replace('-', '_')
        foreach ($required in @(
                "src/$import/__init__.py", "src/$import/py.typed",
                'README.md', 'README.en.md', 'LICENSE')) {
            if (-not (Test-Path -LiteralPath (Join-Path $directory $required) -PathType Leaf)) {
                Add-Issue $manifest "missing $required"
            }
        }
        $initPath = Join-Path $directory "src/$import/__init__.py"
        if ((Test-Path -LiteralPath $initPath -PathType Leaf) -and
            (Read-Text $initPath) -cnotmatch '(?m)^__all__\s*=') {
            Add-Issue $manifest 'public __init__.py must declare __all__ explicitly'
        }
        $tests = @(Get-ChildItem -LiteralPath (Join-Path $directory 'tests') -Recurse -File `
                -Filter 'test_*.py' -ErrorAction SilentlyContinue)
        if ($tests.Count -eq 0) { Add-Issue $manifest 'missing tests/test_*.py' }
        if ((Get-TomlScalar $project 'readme') -cne 'README.md') {
            Add-Issue $manifest 'readme must be README.md'
        }
        if (-not (Get-TomlScalar $project 'license')) { Add-Issue $manifest 'missing license' }
        if ((Get-TomlScalar $project 'requires-python') -cnotmatch '>=3\.11') {
            Add-Issue $manifest 'requires-python must include >=3.11'
        }
        if (-not (Get-TomlSection $text 'build-system')) { Add-Issue $manifest 'missing build-system' }
        $find = Get-TomlSection $text 'tool.setuptools.packages.find'
        if ($find -cnotmatch '(?m)^where\s*=\s*\[\s*"src"\s*\]') {
            Add-Issue $manifest 'setuptools packages.find must use where = ["src"]'
        }
        $runtime = @(Get-TomlArray $project 'dependencies')
        $extrasText = Get-TomlSection $text 'project.optional-dependencies'
        $extras = @([regex]::Matches($extrasText, '"([^"]+)"') | ForEach-Object { $_.Groups[1].Value })
        $runtimeExternal = if ($rule.ContainsKey('runtimeExternal')) {
            @($rule.runtimeExternal)
        } else { @($rule.external) }
        Test-AllowedDependencies $name $runtime @($rule.internal) $runtimeExternal 'runtime'
        Test-AllowedDependencies $name $extras @($rule.internal) @($rule.external) 'optional'
    }
    foreach ($name in $contract.packages.Keys) {
        if (-not $seen.ContainsKey($name)) {
            Add-Issue 'scripts/structure-contract.json' "registered package has no manifest: $name"
        }
    }

    $rootManifest = Join-Path $rootPath 'pyproject.toml'
    $rootText = Read-Text $rootManifest
    foreach ($table in @('project', 'build-system', 'dependency-groups', 'tool.uv.workspace')) {
        if ($rootText -cmatch "(?m)^\[$([regex]::Escape($table))\]") {
            Add-Issue 'pyproject.toml' "root tool-only manifest must not contain [$table]"
        }
    }
    foreach ($file in $files) {
        if ($file -match '(^|/)(\.venv|__pycache__|\.pytest_cache|\.ruff_cache|\.mypy_cache|dist)/' -or
            $file -match '\.egg-info/' -or $file -match '(^|/)\.env$' -or $file -eq 'uv.lock') {
            Add-Issue $file 'generated environment, cache, build artifact or secret must not be committed'
        }
        if ($file -match '(^|/)build/' -and $file -cnotmatch '^harness/build/') {
            Add-Issue $file 'build artifacts outside harness/build must not be committed'
        }
        if ($file -match '^\.codegraph/' -and $file -cne '.codegraph/.gitignore') {
            Add-Issue $file 'local CodeGraph state must not be committed'
        }
        if ($file -match '^src/') { Add-Issue $file 'source must live inside a Distribution, not root src/' }
    }

    $vendor = '^(\.agents/|\.opencode/|\.specify/|\.github/|specs/)'
    $switch = '[简体中文](README.md) | [English](README.en.md)'
    foreach ($file in $files) {
        if ($file -match $vendor) { continue }
        if ($file -eq 'README.md' -or $file -cmatch '/README\.md$') {
            $english = $file -replace 'README\.md$', 'README.en.md'
            $englishPath = Join-Path $rootPath $english
            if (-not $fileSet.ContainsKey($english) -or
                -not (Test-Path -LiteralPath $englishPath -PathType Leaf)) {
                Add-Issue $file 'missing bilingual counterpart README.en.md'
                continue
            }
            foreach ($document in @($file, $english)) {
                $documentPath = Join-Path $rootPath $document
                if (-not (Test-Path -LiteralPath $documentPath -PathType Leaf)) { continue }
                $head = (Get-Content -LiteralPath $documentPath -TotalCount 8) -join "`n"
                if (-not $head.Contains($switch)) {
                    Add-Issue $document 'missing language switch line within the first 8 lines'
                }
            }
        }
    }

    $agents = Join-Path $rootPath 'AGENTS.md'
    if (Test-Path -LiteralPath $agents -PathType Leaf) {
        $bytes = (Get-Item -LiteralPath $agents).Length
        if ($bytes -gt [int]$contract.agentsMaxBytes) {
            Add-Issue 'AGENTS.md' "agent entry point exceeds its context budget: $bytes > $($contract.agentsMaxBytes) bytes"
        }
    }
} catch {
    Add-Issue 'structure' $_.Exception.Message
} finally {
    Pop-Location
}

foreach ($issue in $issues) { Write-Host "ERROR: $issue" }
Write-Host "Structure checks: $($issues.Count) error(s)."
if ($issues.Count -gt 0) { exit 1 }
exit 0
