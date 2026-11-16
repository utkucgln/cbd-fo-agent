<#
.SYNOPSIS
  Builds the Teams app package (manifest + icons) for the CTSO Approvals tab. No bot: a personal tab with Teams SSO.

.EXAMPLE
  ./scripts/package-teams-app.ps1 -PublicBaseUrl https://approvals.cbd.example -EntraClientId <app-client-id>
  # -> dist/cbd-ctso-approvals-teams.zip; upload in Teams admin center > Manage apps > Upload new app

.NOTES
  The Entra app's Application ID URI must be api://<host>/<client-id> (scripts/setup-entra.ps1 sets it), and the
  same host must serve the app over HTTPS.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PublicBaseUrl,
    [Parameter(Mandatory)][string]$EntraClientId,
    [string]$TeamsAppId = "",
    [string]$Version = "1.0.0",
    [string]$DeveloperName = "Commercial Bank of Dubai - Technology",
    [string]$PrivacyUrl = "",
    [string]$TermsUrl = ""
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$base = $PublicBaseUrl.TrimEnd("/")
$uri = [Uri]$base
if ($uri.Scheme -ne "https") { throw "Teams tabs must be served over HTTPS." }
$idFile = Join-Path $root "teams/.teams-app-id"
if (-not $TeamsAppId) {
    # Keep the Teams app ID stable across rebuilds so updates replace the same app.
    $TeamsAppId = if (Test-Path $idFile) { (Get-Content $idFile -Raw).Trim() } else { [guid]::NewGuid().ToString() }
}
Set-Content -Path $idFile -Value $TeamsAppId -NoNewline

$values = @{
    TEAMS_APP_ID     = $TeamsAppId
    DEVELOPER_NAME   = $DeveloperName
    PUBLIC_BASE_URL  = $base
    PUBLIC_HOST      = $uri.Host
    PRIVACY_URL      = $(if ($PrivacyUrl) { $PrivacyUrl } else { "$base/" })
    TERMS_URL        = $(if ($TermsUrl) { $TermsUrl } else { "$base/" })
    ENTRA_CLIENT_ID  = $EntraClientId
    ENTRA_APP_ID_URI = "api://$($uri.Host)/$EntraClientId"
}
$manifest = Get-Content (Join-Path $root "teams/manifest.template.json") -Raw
foreach ($k in $values.Keys) { $manifest = $manifest.Replace('${' + $k + '}', $values[$k]) }
$manifest = $manifest.Replace('"version": "1.0.0"', "`"version`": `"$Version`"")
if ($manifest -match '\$\{[A-Z_]+\}') { throw "Unresolved placeholder in manifest: $($Matches[0])" }
$null = $manifest | ConvertFrom-Json  # fail early on invalid JSON

$stage = Join-Path ([IO.Path]::GetTempPath()) "teams-pkg-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    [IO.File]::WriteAllText((Join-Path $stage "manifest.json"), $manifest, (New-Object Text.UTF8Encoding($false)))
    Copy-Item (Join-Path $root "teams/color.png"), (Join-Path $root "teams/outline.png") $stage
    $dist = Join-Path $root "dist"
    New-Item -ItemType Directory -Force -Path $dist | Out-Null
    $zip = Join-Path $dist "cbd-ctso-approvals-teams.zip"
    Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zip -Force
} finally {
    Remove-Item $stage -Recurse -Force
}
Write-Host "Teams app package: $zip" -ForegroundColor Green
Write-Host "  App ID $TeamsAppId, tab $base/teams?host=teams, SSO resource $($values.ENTRA_APP_ID_URI)"
