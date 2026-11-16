<#
.SYNOPSIS
  Discovers an Azure OpenAI / AI Services model deployment with the Azure CLI and writes .env for the local demo.

.EXAMPLE
  ./scripts/setup-azure.ps1                                   # auto-discover (prefers UAE North + gpt-5-mini)
  ./scripts/setup-azure.ps1 -ResourceGroup rg-demo-uae -AccountName ai-asdw1wmf1 -Deployment gpt-5-mini
  ./scripts/setup-azure.ps1 -AssignRole                       # also grant yourself 'Cognitive Services OpenAI User'
#>
[CmdletBinding()]
param(
    [string]$ResourceGroup,
    [string]$AccountName,
    [string]$Deployment = "gpt-5-mini",
    [string]$PreferredLocation = "uaenorth",
    [string]$ApiVersion = "2025-04-01-preview",
    [string]$RealtimeDeployment = "gpt-realtime-1.5",
    [string]$RealtimeVoice = "marin",
    [switch]$AssignRole
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

function Invoke-Az {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$AzArgs)
    $out = & az @AzArgs --only-show-errors -o json 2>&1
    if ($LASTEXITCODE -ne 0) { throw "az $($AzArgs -join ' ') failed: $out" }
    if (-not $out) { return $null }
    return ($out | Out-String | ConvertFrom-Json)
}

Write-Host "Checking Azure CLI login..." -ForegroundColor Cyan
try { $account = Invoke-Az account show } catch { throw "Not logged in. Run 'az login' (and 'az account set -s <subscription>') first." }
Write-Host "  Subscription: $($account.name) ($($account.id))"
Write-Host "  Tenant:       $($account.tenantId)"

if (-not $AccountName) {
    Write-Host "Discovering AI Services / Azure OpenAI accounts with deployment '$Deployment'..." -ForegroundColor Cyan
    $accounts = Invoke-Az cognitiveservices account list --query "[?kind=='AIServices' || kind=='OpenAI'].{name:name, rg:resourceGroup, location:location}"
    $ordered = @($accounts | Where-Object { $_.location -eq $PreferredLocation }) + @($accounts | Where-Object { $_.location -ne $PreferredLocation })
    foreach ($a in $ordered) {
        $deps = Invoke-Az cognitiveservices account deployment list -n $a.name -g $a.rg --query "[].name"
        if ($deps -contains $Deployment) { $AccountName = $a.name; $ResourceGroup = $a.rg; break }
    }
    if (-not $AccountName) { throw "No account with a deployment named '$Deployment' found. Pass -AccountName/-ResourceGroup/-Deployment explicitly." }
}
elseif (-not $ResourceGroup) {
    $ResourceGroup = (Invoke-Az cognitiveservices account list --query "[?name=='$AccountName'].resourceGroup | [0]")
    if (-not $ResourceGroup) { throw "Account '$AccountName' not found in the current subscription." }
}

$acct = Invoke-Az cognitiveservices account show -n $AccountName -g $ResourceGroup
$deps = Invoke-Az cognitiveservices account deployment list -n $AccountName -g $ResourceGroup --query "[].{name:name, model:properties.model.name, version:properties.model.version}"
$dep = $deps | Where-Object { $_.name -eq $Deployment }
if (-not $dep) { throw "Deployment '$Deployment' not found on $AccountName. Available: $(($deps.name) -join ', ')" }
Write-Host "  Account:      $AccountName ($($acct.location), rg $ResourceGroup)"
Write-Host "  Endpoint:     $($acct.properties.endpoint)"
Write-Host "  Deployment:   $Deployment ($($dep.model) $($dep.version))"
if ($acct.properties.publicNetworkAccess -eq "Disabled") {
    Write-Warning "Public network access is disabled on $AccountName; calls from this machine will fail unless you are on its private network."
}

Write-Host "Checking your data-plane role on the account..." -ForegroundColor Cyan
$me = Invoke-Az ad signed-in-user show --query "{id:id, upn:userPrincipalName, name:displayName}"
$roles = Invoke-Az role assignment list --assignee $me.id --scope $acct.id --include-inherited --query "[].roleDefinitionName"
$dataRoles = @("Cognitive Services OpenAI User", "Cognitive Services OpenAI Contributor", "Cognitive Services User", "Azure AI User", "Azure AI Developer", "Foundry User")
if (-not ($roles | Where-Object { $dataRoles -contains $_ })) {
    if ($AssignRole) {
        Write-Host "  Assigning 'Cognitive Services OpenAI User' to $($me.upn)..."
        Invoke-Az role assignment create --assignee-object-id $me.id --assignee-principal-type User --role "Cognitive Services OpenAI User" --scope $acct.id | Out-Null
        Write-Host "  Assigned. RBAC can take a few minutes to propagate."
    }
    else {
        Write-Warning "No data-plane role found (Owner alone is not enough). Re-run with -AssignRole or ask an admin for 'Cognitive Services OpenAI User'."
    }
}
else {
    Write-Host "  OK: $((@($roles | Where-Object { $dataRoles -contains $_ })) -join ', ')"
}

$envPath = Join-Path $root ".env"

Write-Host "Discovering the realtime deployment '$RealtimeDeployment' for the Teams voice experience..." -ForegroundColor Cyan
$rtEndpoint = ""
$allAccounts = Invoke-Az cognitiveservices account list --query "[?kind=='AIServices' || kind=='OpenAI'].{name:name, rg:resourceGroup, location:location, sub:properties.customSubDomainName}"
$rtCandidates = @($allAccounts | Where-Object { $_.name -eq $AccountName }) + @($allAccounts | Where-Object { $_.name -ne $AccountName })
foreach ($a in $rtCandidates) {
    $names = Invoke-Az cognitiveservices account deployment list -n $a.name -g $a.rg --query "[?properties.capabilities.realtime=='true'].name"
    if ($names -contains $RealtimeDeployment) {
        $rtEndpoint = "https://$($a.sub).openai.azure.com"
        Write-Host "  Found on $($a.name) ($($a.location)): $rtEndpoint"
        if ($a.location -notin @("eastus2", "swedencentral")) { Write-Warning "Realtime WebRTC is documented for East US 2 and Sweden Central only." }
        break
    }
}
if (-not $rtEndpoint) { Write-Warning "No deployment named '$RealtimeDeployment' found; the Teams preview will fall back to text chat." }
$secret = $null
if (Test-Path $envPath) {
    $line = Select-String -Path $envPath -Pattern '^CONFIRMATION_SECRET=(.+)$' | Select-Object -First 1
    if ($line) { $secret = $line.Matches[0].Groups[1].Value }
}
if (-not $secret) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secret = -join ($bytes | ForEach-Object { $_.ToString("x2") })
}

$content = @"
# Generated by scripts/setup-azure.ps1 on $(Get-Date -Format s). Auth uses your Azure CLI login (no keys).
AZURE_OPENAI_ENDPOINT=$($acct.properties.endpoint)
AZURE_OPENAI_DEPLOYMENT=$Deployment
AZURE_OPENAI_API_VERSION=$ApiVersion
AZURE_TENANT_ID=$($account.tenantId)
AGENT_REASONING_EFFORT=low
DEMO_APPROVER_NAME=$($me.name) (CTSO demo)
DEMO_APPROVER_UPN=$($me.upn)
CONFIRMATION_SECRET=$secret
CONFIRMATION_TTL_SECONDS=600
AZURE_REALTIME_ENDPOINT=$rtEndpoint
AZURE_REALTIME_DEPLOYMENT=$RealtimeDeployment
AZURE_REALTIME_VOICE=$RealtimeVoice
AZURE_REALTIME_TRANSCRIBE_MODEL=whisper-1
"@
[System.IO.File]::WriteAllText($envPath, $content, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Wrote $envPath" -ForegroundColor Green
