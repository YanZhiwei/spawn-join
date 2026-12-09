#Requires -Version 7.0
<#
.SYNOPSIS
Replace the ADR-0022 implementation block after the native Delivery Close.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^(?!.*\.\.)(?!.*\.$)[A-Za-z0-9][A-Za-z0-9._-]{0,79}$')]
    [string]$Run,
    [string]$TargetBranch = 'main',
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [string]$OriginalPullRequestPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot 'evidence-records.ps1')
. (Join-Path $PSScriptRoot 'close-adr-0022.ps1')

$Root = (Resolve-Path -LiteralPath $Root).Path
$base = & git -C $Root rev-parse --verify HEAD
if ($LASTEXITCODE -ne 0 -or $base -notmatch '^[0-9a-f]{40}$') { throw 'Cannot resolve the Close checkout HEAD.' }
$evidencePath = ".specify/delivery/$Run/evidence.md"
$baseBlob = Get-TreeBlob $Root $base $evidencePath
if ($baseBlob -and (Split-DeliveryEvidence (Get-TreeText $Root $baseBlob)).Outcome) {
    Write-Host 'Close already published for this run. No follow-up is required.'
    return
}

$parts = Split-DeliveryEvidence (Get-Content -LiteralPath (Join-Path $Root $evidencePath) -Raw -Encoding utf8)
if (-not $parts.Outcome -or $parts.Outcome['delivery_run'] -cne $Run) { throw 'Run native Delivery Close for this run first.' }
$expected = Get-CloseAdr0022ExpectedText -Root $Root -Base $base -MergeBase $base -EvidencePath $evidencePath `
    -Parts $parts -Repository $parts.Outcome['repository'] -TargetBranch $TargetBranch -OriginalPullRequestPath $OriginalPullRequestPath

$adrFile = Join-Path $Root $adr0022Path
$item = Get-Item -LiteralPath $adrFile -Force
for ($folder = $item; $folder -and $folder.FullName -ne $Root; $folder = Get-Item -LiteralPath $folder.PSParentPath -Force) {
    if ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'ADR-0022 must be a regular file inside the checkout.' }
}
$working = Get-Content -LiteralPath $adrFile -Raw -Encoding utf8
$normalized = $working.Replace("`r`n", "`n") -creplace '\n\z', ''
if ($normalized -ceq $expected) {
    Write-Host 'The ADR-0022 implementation block is already current.'
    return
}
if ($normalized -cne (Get-TreeText $Root (Get-TreeBlob $Root $base $adr0022Path))) {
    throw 'The working copy of ADR-0022 has other edits. Prepare Close from the target branch.'
}
$text = "$expected`n"
if ($working.Contains("`r`n")) { $text = $text.Replace("`n", "`r`n") }
$temporary = Join-Path $item.DirectoryName ('.adr-0022-' + [guid]::NewGuid().ToString('N') + '.tmp')
try {
    [IO.File]::WriteAllText($temporary, $text)
    [IO.File]::Move($temporary, $adrFile, $true)
} finally {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }
}
Write-Host "Updated the ADR-0022 implementation block for $Run. Include it with the same-run Evidence in one Close PR."
