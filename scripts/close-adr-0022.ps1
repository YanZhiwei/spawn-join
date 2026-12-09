$adr0022Path = 'docs/decisions/agent/0022-personal-agent-recurring-schedules.md'
$adrReviewPolicy = '.specify/adr-review.json'
$policyPath = Join-Path (Split-Path -Parent $PSScriptRoot) $adrReviewPolicy
$adrReviewRules = Get-Content -LiteralPath $policyPath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
if (-not $adrReviewRules[$adr0022Path]) { throw 'Missing ADR-0022 scope in the project ADR Review policy.' }
$schedulePaths = @($adr0022Path, $adrReviewPolicy) + @($adrReviewRules[$adr0022Path])

function Get-TreeBlob {
    param([string]$Root, [string]$Revision, [string]$Path)
    $entry = & git -C $Root ls-tree --full-tree $Revision -- $Path
    if ($LASTEXITCODE -ne 0) { throw "Cannot read Git tree $Revision." }
    if (-not $entry) { return '' }
    $pattern = if ($Path -ceq $adr0022Path) { '^100644 blob ([0-9a-f]{40})\t' } else { '^100(?:644|755) blob ([0-9a-f]{40})\t' }
    if ($entry -cnotmatch $pattern) {
        if ($Path -ceq $adr0022Path) { throw "Missing regular ADR-0022 file at $Revision." }
        throw "Missing regular evidence file at $Revision / $Path."
    }
    return $Matches[1]
}

function Get-TreeText {
    param([string]$Root, [string]$Blob)
    $text = (& git -C $Root cat-file blob $Blob) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "Cannot read Git blob $Blob." }
    return $text
}

function Get-CloseAdr0022ExpectedText {
    param(
        [string]$Root, [string]$Base, [string]$MergeBase, [string]$EvidencePath,
        [hashtable]$Parts, [string]$Repository, [string]$TargetBranch,
        [string]$OriginalPullRequestPath, [string]$FollowUpNumber
    )
    $outcome = $Parts.Outcome
    if (-not $outcome -or $outcome['outcome'] -cne 'merged' -or $outcome['status'] -cne 'delivered' -or
        $outcome['provider'] -cne 'github' -or $Repository -notmatch '^[\w.-]+/[\w.-]+$' -or
        $outcome['repository'] -ine $Repository -or $outcome['number'] -notmatch '^[1-9][0-9]*$' -or -not $TargetBranch) {
        throw 'ADR-0022 Close needs a merged original GitHub PR in the target repository.'
    }
    $number = $outcome['number']
    $url = "https://github.com/$Repository/pull/$number"
    $merged = $outcome['merged_revision']
    if ($number -eq $FollowUpNumber -or $outcome['pull_request'] -ine $url -or $merged -notmatch '^[0-9a-f]{40}$' -or
        $outcome['effective_head'] -cne $merged) {
        throw 'ADR-0022 Close has an invalid original PR identity or merge SHA.'
    }
    & git -C $Root merge-base --is-ancestor $merged $MergeBase
    if ($LASTEXITCODE -ne 0) { throw 'The original PR merge SHA must be in the Close branch base.' }

    $mergedBlob = Get-TreeBlob $Root $merged $EvidencePath
    if (-not $mergedBlob) { throw 'The original PR merge has no same-run Evidence.' }
    $mergedParts = Split-DeliveryEvidence (Get-TreeText $Root $mergedBlob)
    $review = Get-EvidenceFields $mergedParts.History
    if ($mergedParts.Outcome -or $review['evidence_path'] -cne $EvidencePath -or
        $review['delivery_run'] -cne $outcome['delivery_run'] -or $review['lane'] -cne $outcome['lane'] -or
        $review['adr_0022_review'] -cne 'pass' -or $review['reviewed_head'] -notmatch '^[0-9a-f]{40}$' -or
        $review['adr_0022_reviewed_head'] -cne $review['reviewed_head'] -or $outcome['reviewed_head'] -cne $review['reviewed_head']) {
        throw 'The original PR has no matching passing Review for ADR-0022.'
    }
    if (-not $Parts.History.StartsWith($mergedParts.History, [StringComparison]::Ordinal)) {
        throw 'ADR-0022 Close must preserve the original PR validation history.'
    }

    $baseBlob = Get-TreeBlob $Root $Base $EvidencePath
    if (-not $baseBlob) { throw 'The target branch has no original Evidence to close.' }
    if ((Split-DeliveryEvidence (Get-TreeText $Root $baseBlob)).Outcome) {
        throw 'The target branch already contains the Close outcome for this run.'
    }
    & git -C $Root diff --quiet --no-ext-diff --no-textconv --no-renames $merged $Base -- @schedulePaths
    if ($LASTEXITCODE -ne 0) { throw 'ADR-0022 inputs changed on the target branch after the original merge. Review the newer change.' }

    if ($OriginalPullRequestPath) {
        $original = Get-Content -LiteralPath $OriginalPullRequestPath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    } else {
        $response = & gh api --hostname github.com "repos/$Repository/pulls/$number"
        if ($LASTEXITCODE -ne 0) { throw 'Could not verify the original PR with GitHub.' }
        $original = ($response -join "`n") | ConvertFrom-Json -AsHashtable
    }
    if ($original['merged'] -ne $true -or [string]$original['number'] -cne $number -or
        $original['base']['repo']['full_name'] -ine $Repository -or $original['base']['ref'] -cne $TargetBranch -or
        $original['merge_commit_sha'] -cne $merged -or $original['head']['sha'] -cne $outcome['original_pr_head']) {
        throw 'The original PR merge SHA, published head or target does not match GitHub.'
    }
    # The merge must publish the run, since a later squash can inherit its passing Evidence verbatim.
    & git -C $Root diff --quiet --no-ext-diff --no-textconv --no-renames "${merged}^1" $merged -- ":(literal)$EvidencePath"
    if ($LASTEXITCODE -eq 0) { throw 'The original PR merge did not publish this run Evidence.' }
    if ($LASTEXITCODE -ne 1) { throw 'Cannot verify the Evidence change introduced by the original PR merge.' }
    if ($review['pull_request'] -notin @('pending', 'none', 'not-created', 'not-published',
            'not-yet-published', $number, "#$number", "$Repository#$number", $url)) {
        throw 'The merged Review belongs to a different original PR.'
    }

    $adr = Get-TreeBlob $Root $Base $adr0022Path
    if (-not $adr) { throw 'Missing ADR-0022 on the target branch.' }
    $text = Get-TreeText $Root $adr
    $begin = '<!-- ADR-0022-IMPLEMENTATION-BEGIN -->'
    $end = '<!-- ADR-0022-IMPLEMENTATION-END -->'
    $section = [regex]::Matches($text, '(?m)^## Verification and implementation status[ \t]*$')
    $block = [regex]::Matches($text, "(?ms)^$begin\n.*?^$end$")
    if ($section.Count -ne 1 -or $block.Count -ne 1 -or
        [regex]::Matches($text, [regex]::Escape($begin)).Count -ne 1 -or
        [regex]::Matches($text, [regex]::Escape($end)).Count -ne 1 -or
        $block[0].Index -lt $section[0].Index -or
        $text.Substring($section[0].Index + $section[0].Length, $block[0].Index - $section[0].Index - $section[0].Length) -match '(?m)^## ' -or
        $block[0].Value -match '(?m)^## ') {
        throw 'ADR-0022 must have one implementation block in its existing verification section.'
    }
    $replacement = @(
        $begin,
        "- 实现状态：已合入 [#$number]($url)。",
        ('- 已核验合并提交：`{0}`。' -f $merged),
        "- 本次验证：[交付 Evidence](../../../$EvidencePath)。",
        $end
    ) -join "`n"
    return $text.Remove($block[0].Index, $block[0].Length).Insert($block[0].Index, $replacement)
}
