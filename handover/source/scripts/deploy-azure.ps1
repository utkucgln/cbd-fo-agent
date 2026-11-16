<#
.SYNOPSIS
  Deploys the demo to Azure Container Apps: public HTTPS URL, protected by the access-key sign-in screen.
  Uses az CLI only. The app calls Azure OpenAI with its managed identity (no API keys).

.EXAMPLE
  ./scripts/deploy-azure.ps1
  ./scripts/deploy-azure.ps1 -ResourceGroup rg-cbd-approvals-demo -Location swedencentral
#>
[CmdletBinding()]
param(
    [string]$ResourceGroup = "rg-cbd-approvals-demo",
    [string]$Location = "swedencentral",
    [string]$AppName = "cbd-approvals-demo"
)
$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Invoke-Az {
    $out = & az @args
    # Only the first two words are echoed so secrets passed as arguments never reach the console.
    if ($LASTEXITCODE -ne 0) { throw "az $($args[0]) $($args[1]) failed (exit $LASTEXITCODE)." }
    $out
}

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

# --- Settings from .env (written by setup-azure.ps1) ---------------------------------------------
if (-not (Test-Path .env)) { throw "No .env found. Run ./scripts/setup-azure.ps1 first." }
$cfg = @{}
foreach ($line in Get-Content .env) {
    if ($line -match '^\s*([A-Z0-9_]+)\s*=(.*)$') { $cfg[$Matches[1]] = $Matches[2].Trim() }
}
foreach ($k in "AZURE_OPENAI_ENDPOINT", "DEMO_ACCESS_KEY", "CONFIRMATION_SECRET") {
    if (-not $cfg[$k]) { throw "$k is missing in .env." }
}

$subId = Invoke-Az account show --query id -o tsv
$tenantId = Invoke-Az account show --query tenantId -o tsv
$sha = [Security.Cryptography.SHA256]::Create()
$suffix = (([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes("$subId/$ResourceGroup")))) -replace "-", "").Substring(0, 6).ToLower()
$acr = "acrcbdappr$suffix"
$envName = "cae-$AppName"
$tag = Get-Date -Format "yyyyMMddHHmmss"
$image = "$acr.azurecr.io/cbd-approvals:$tag"

if (-not (az extension show --name containerapp --query name -o tsv 2>$null)) {
    Step "Installing the containerapp az extension"
    Invoke-Az extension add --name containerapp --only-show-errors | Out-Null
}

# --- Resource group + registry + image -----------------------------------------------------------
Step "Resource group $ResourceGroup ($Location)"
Invoke-Az group create -n $ResourceGroup -l $Location --tags project=cbd-approvals-demo -o none

Step "Container registry $acr"
if (-not (az acr show -n $acr -g $ResourceGroup --query id -o tsv 2>$null)) {
    Invoke-Az acr create -n $acr -g $ResourceGroup -l $Location --sku Basic --admin-enabled false -o none
}
$acrId = Invoke-Az acr show -n $acr -g $ResourceGroup --query id -o tsv

Step "Building image $image in ACR"
$run = Invoke-Az acr build -r $acr -t "cbd-approvals:$tag" --no-logs -o json . | ConvertFrom-Json
if ($run.status -ne "Succeeded") { throw "Image build finished with status $($run.status). Inspect: az acr task logs -r $acr --run-id $($run.runId)" }

# --- Container Apps environment + app ------------------------------------------------------------
Step "Container Apps environment $envName"
if (-not (az containerapp env show -n $envName -g $ResourceGroup --query id -o tsv 2>$null)) {
    Invoke-Az containerapp env create -n $envName -g $ResourceGroup -l $Location -o none
}

Step "Container app $AppName"
if (-not (az containerapp show -n $AppName -g $ResourceGroup --query id -o tsv 2>$null)) {
    # Start from a public placeholder so the managed identity exists before it needs to pull from ACR.
    Invoke-Az containerapp create -n $AppName -g $ResourceGroup --environment $envName `
        --image mcr.microsoft.com/k8se/quickstart:latest --ingress external --target-port 80 `
        --system-assigned --min-replicas 1 --max-replicas 1 --cpu 1 --memory 2Gi -o none
}
$principalId = Invoke-Az containerapp show -n $AppName -g $ResourceGroup --query identity.principalId -o tsv

# --- Role assignments for the app's managed identity ---------------------------------------------
function Grant($role, $scope) {
    $existing = az role assignment list --assignee $principalId --role $role --scope $scope --query "[0].id" -o tsv 2>$null
    if (-not $existing) {
        Invoke-Az role assignment create --assignee-object-id $principalId --assignee-principal-type ServicePrincipal `
            --role $role --scope $scope -o none
    }
    Write-Host "  $role -> $($scope.Split('/')[-1])"
}

function Get-AiAccountId($endpoint) {
    $subdomain = ([Uri]$endpoint).Host.Split(".")[0]
    $id = Invoke-Az cognitiveservices account list --query "[?properties.customSubDomainName=='$subdomain'].id | [0]" -o tsv
    if (-not $id) { throw "No Azure AI account with subdomain '$subdomain' in this subscription." }
    $id
}

Step "Granting the app identity access (AcrPull + Azure OpenAI)"
Grant "AcrPull" $acrId
$aiAccounts = @(Get-AiAccountId $cfg["AZURE_OPENAI_ENDPOINT"])
if ($cfg["AZURE_REALTIME_ENDPOINT"]) { $aiAccounts += Get-AiAccountId $cfg["AZURE_REALTIME_ENDPOINT"] }
foreach ($id in ($aiAccounts | Select-Object -Unique)) { Grant "Cognitive Services OpenAI User" $id }

Step "Registry, secrets and configuration"
Invoke-Az containerapp registry set -n $AppName -g $ResourceGroup --server "$acr.azurecr.io" --identity system -o none
$secrets = @("access-key=$($cfg['DEMO_ACCESS_KEY'])", "confirmation-secret=$($cfg['CONFIRMATION_SECRET'])")
if ($cfg["DEMO_ADMIN_KEY"]) { $secrets += "admin-key=$($cfg['DEMO_ADMIN_KEY'])" }
Invoke-Az containerapp secret set -n $AppName -g $ResourceGroup --secrets @secrets -o none
Invoke-Az containerapp ingress update -n $AppName -g $ResourceGroup --target-port 8000 -o none

$vars = @(
    "AZURE_TENANT_ID=$tenantId",
    "DEMO_ACCESS_KEY=secretref:access-key",
    "CONFIRMATION_SECRET=secretref:confirmation-secret"
)
if ($cfg["DEMO_ADMIN_KEY"]) { $vars += "DEMO_ADMIN_KEY=secretref:admin-key" }
foreach ($k in "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_API_VERSION", "AGENT_REASONING_EFFORT",
               "DEMO_APPROVER_NAME", "DEMO_APPROVER_UPN", "CONFIRMATION_TTL_SECONDS", "AZURE_REALTIME_ENDPOINT",
               "AZURE_REALTIME_DEPLOYMENT", "AZURE_REALTIME_VOICE", "AZURE_REALTIME_TRANSCRIBE_MODEL") {
    if ($cfg[$k]) { $vars += "$k=$($cfg[$k])" }
}

Step "Deploying image"
# Role assignments can take a minute to propagate; the first pull may be refused.
for ($i = 1; $i -le 6; $i++) {
    az containerapp update -n $AppName -g $ResourceGroup --image $image --set-env-vars @vars -o none 2>$null
    if ($LASTEXITCODE -eq 0) { break }
    if ($i -eq 6) { throw "containerapp update failed. Check: az containerapp revision list -n $AppName -g $ResourceGroup -o table" }
    Write-Host "  waiting for role propagation (attempt $i)..."
    Start-Sleep -Seconds 20
}

# --- Verify --------------------------------------------------------------------------------------
$fqdn = Invoke-Az containerapp show -n $AppName -g $ResourceGroup --query properties.configuration.ingress.fqdn -o tsv
$url = "https://$fqdn"
Step "Waiting for $url/healthz"
$healthy = $false
for ($i = 1; $i -le 30 -and -not $healthy; $i++) {
    try { $healthy = (Invoke-RestMethod "$url/healthz" -TimeoutSec 10).status -eq "ok" } catch { Start-Sleep -Seconds 10 }
}
if (-not $healthy) { throw "App did not become healthy. Logs: az containerapp logs show -n $AppName -g $ResourceGroup --tail 100" }

Write-Host "`nDeployed: $url" -ForegroundColor Green
Write-Host "Teams preview: $url/teams"
Write-Host "Access key: the DEMO_ACCESS_KEY value in .env"
if ($cfg["DEMO_ADMIN_KEY"]) { Write-Host "Rules admin key: the DEMO_ADMIN_KEY value in .env" }
