# Publish .scratch/passive-allocation/issues/*.md as GitHub Issues.
#
# Usage:
#   $env:GITHUB_TOKEN = "<fine-grained PAT with Issues: Read and write>"
#   .\.scratch\publish-issues.ps1
#
# Idempotent: an existing issue with the same title is reused, not duplicated.
# Creates issues in dependency order and writes "Blocked by: #N" into the body.

param(
    [string]$Owner = "soragu",
    [string]$Repo  = "passive-allocation-agent",
    [string]$Token = $env:GITHUB_TOKEN
)

$ErrorActionPreference = "Stop"

if (-not $Token) {
    throw "Set GITHUB_TOKEN first (fine-grained PAT, permission: Issues: Read and write)"
}

$api = "https://api.github.com/repos/$Owner/$Repo"
$headers = @{
    Authorization          = "Bearer $Token"
    Accept                 = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
    "User-Agent"           = "publish-issues"
}

function Invoke-GH {
    param([string]$Method, [string]$Uri, $Body)
    $p = @{
        Method      = $Method
        Uri         = $Uri
        Headers     = $headers
        ContentType = "application/json; charset=utf-8"
    }
    if ($null -ne $Body) { $p.Body = ($Body | ConvertTo-Json -Depth 6) }
    try {
        Invoke-RestMethod @p
    } catch {
        $detail = $_.ErrorDetails.Message
        if ($detail -match 'Resource not accessible') {
            throw @"
403 Forbidden: this token has no write permission.

Fix the PAT:
  - Fine-grained: Permissions -> Repository permissions -> Issues = Read and write
                  Repository access -> Only select repositories -> passive-allocation-agent
  - Classic:      scope 'public_repo' (or 'repo' for private)
"@
        }
        throw
    }
}

# 0) verify repo access
$info = Invoke-GH -Method GET -Uri $api
Write-Host "repo: $($info.full_name)  (open issues: $($info.open_issues_count))"
if ($info.permissions -and -not $info.permissions.push) {
    Write-Warning "token looks read-only (permissions.push = false); issue creation will likely 403."
}

# 1) ensure label exists
try {
    Invoke-GH -Method GET -Uri "$api/labels/ready-for-agent" | Out-Null
} catch {
    Invoke-GH -Method POST -Uri "$api/labels" -Body @{
        name = "ready-for-agent"; color = "0e8a16"; description = "Ready for an agent to pick up"
    } | Out-Null
    Write-Host "created label: ready-for-agent"
}

# 2) collect existing issues by title (idempotency)
$existing = @{}
$page = 1
while ($true) {
    $batch = Invoke-GH -Method GET -Uri "$api/issues?state=all&per_page=100&page=$page"
    if ($null -eq $batch) { break }
    foreach ($i in $batch) { if (-not $i.pull_request) { $existing[$i.title] = $i.number } }
    if ($batch.Count -lt 100) { break }
    $page++
}

# 3) dependency order: blockers first
$order = @(
    @{ key = "01"; file = "01-skeleton-and-first-report.md";           deps = @() },
    @{ key = "02"; file = "02-oracle-persistence.md";                  deps = @("01") },
    @{ key = "03"; file = "03-dca-and-core-satellite.md";              deps = @("02") },
    @{ key = "04"; file = "04-data-quality-gate.md";                   deps = @("02") },
    @{ key = "05"; file = "05-push-notifications.md";                  deps = @("03", "04") },
    @{ key = "06"; file = "06-scheduler-and-replay.md";                deps = @("05") },
    @{ key = "07"; file = "07-local-entry-page.md";                    deps = @("02") },
    @{ key = "08"; file = "08-execution-ledger-and-monthly-report.md"; deps = @("06") }
)

$nums = @{}
foreach ($t in $order) {
    $path = Join-Path $PSScriptRoot "passive-allocation/issues/$($t.file)"
    if (-not (Test-Path -LiteralPath $path)) { throw "missing ticket file: $path" }

    $raw   = Get-Content -LiteralPath $path -Raw -Encoding UTF8
    $lines = $raw -split "`r?`n"
    $title = (($lines | Where-Object { $_ -match '^# ' } | Select-Object -First 1) -replace '^#\s*', '').Trim()

    $bodyLines = $lines | Where-Object {
        $_ -notmatch '^#\s' -and $_ -notmatch '^\*\*Blocked by:\*\*' -and $_ -notmatch '^\*\*Status:\*\*'
    }
    $body = ($bodyLines -join "`n").Trim()

    if ($t.deps.Count -gt 0) {
        $refs = foreach ($d in $t.deps) { "- #$($nums[$d])  ($d)" }
        $body += "`n`n## Blocked by`n" + ($refs -join "`n")
    } else {
        $body += "`n`n## Blocked by`n- None (can start immediately)"
    }

    if ($existing.ContainsKey($title)) {
        $n = $existing[$title]
        Write-Host ("#{0}  {1}  (exists, reused)" -f $n, $t.key)
    } else {
        $issue = Invoke-GH -Method POST -Uri "$api/issues" -Body @{
            title  = $title
            body   = $body
            labels = @("ready-for-agent")
        }
        $n = $issue.number
        Write-Host ("#{0}  {1}  {2}" -f $n, $t.key, $issue.html_url)
    }
    $nums[$t.key] = $n
}

Write-Host ""
Write-Host "done: $($nums.Count) issues"
$nums.GetEnumerator() | Sort-Object Name | ForEach-Object { "  {0} -> #{1}" -f $_.Name, $_.Value }
