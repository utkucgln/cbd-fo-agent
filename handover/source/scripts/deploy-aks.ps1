<#
.SYNOPSIS
  Deploys the CTSO Approvals Agent to AKS: infrastructure (Bicep), container image (ACR build), Key Vault secrets and
  the Kubernetes manifests (web app + Teams tab, memo portal MCP server, nightly review CronJob).

.DESCRIPTION
  Prerequisites: Azure CLI (with kubelogin: az aks install-cli), kubectl, scripts/setup-entra.ps1 already run,
  TLS certificates imported into Key Vault, deploy/settings.<env>.json filled in. Secrets are read from environment
  variables, never from files:
    $env:CITADEL_API_KEY        Citadel access-contract subscription key (MCP tools; also the LLM key when auth=api-key)
    $env:AZURE_OPENAI_API_KEY   only when azureOpenAI.auth = api-key (defaults to CITADEL_API_KEY)
    $env:AZURE_REALTIME_API_KEY only when azureOpenAI.realtimeAuth = api-key

.EXAMPLE
  # 1. infrastructure first (prints the AKS OIDC issuer that setup-entra.ps1 needs)
  ./scripts/deploy-aks.ps1 -Settings deploy/settings.prod.json -InfraOnly
  # 2. ./scripts/setup-entra.ps1 -PublicHost ... -AksOidcIssuer <issuer> ...
  # 3. application
  $env:CITADEL_API_KEY = "<from the access contract Key Vault>"
  ./scripts/deploy-aks.ps1 -Settings deploy/settings.prod.json -SkipInfra
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Settings,
    [switch]$InfraOnly,
    [switch]$SkipInfra,
    [switch]$SkipBuild
)
$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$s = Get-Content $Settings -Raw | ConvertFrom-Json
$c = $s.connectors
$o = $s.azureOpenAI

if (-not $InfraOnly -and $c.erpMode -eq "mcp" -and -not (Test-Path "config/erp-mapping.d365.json")) {
    throw "ERP_MODE=mcp needs config/erp-mapping.d365.json (start from config/erp-mapping.d365.example.json, validated in the F&O sandbox)."
}

# ---------------------------------------------------------------- 1. infrastructure
az group create -n $s.resourceGroup -l $s.location -o none
$deployment = "approvals-infra"
if (-not $SkipInfra) {
    Write-Host "Deploying infrastructure (Bicep)..." -ForegroundColor Cyan
    az deployment group create -g $s.resourceGroup -n $deployment --template-file deploy/infra/main.bicep --parameters $s.bicepParamFile -o none
    if ($LASTEXITCODE -ne 0) { throw "Infrastructure deployment failed." }
}
$out = az deployment group show -g $s.resourceGroup -n $deployment --query properties.outputs -o json | ConvertFrom-Json
$aks, $acr, $kv = $out.aksName.value, $out.acrName.value, $out.keyVaultName.value
Write-Host "AKS $aks, ACR $acr, Key Vault $kv"
Write-Host "AKS OIDC issuer (for setup-entra.ps1 -AksOidcIssuer): $($out.oidcIssuerUrl.value)" -ForegroundColor Yellow
if ($InfraOnly) { return }
if (-not (Test-Path $s.entraOutputsFile)) { throw "Run scripts/setup-entra.ps1 first (it writes $($s.entraOutputsFile))." }
$entra = Get-Content $s.entraOutputsFile -Raw | ConvertFrom-Json

# ---------------------------------------------------------------- 2. image
$tag = Get-Date -Format "yyyyMMddHHmmss"
$image = "$($out.acrLoginServer.value)/cbd-approvals:$tag"
if (-not $SkipBuild) {
    Write-Host "Building $image in ACR..." -ForegroundColor Cyan
    az acr build -r $acr -t "cbd-approvals:$tag" --no-logs . -o none
    if ($LASTEXITCODE -ne 0) { throw "Image build failed." }
} else {
    $tag = az acr repository show-tags -n $acr --repository cbd-approvals --orderby time_desc --top 1 -o tsv
    $image = "$($out.acrLoginServer.value)/cbd-approvals:$tag"
}

# ---------------------------------------------------------------- 3. Key Vault secrets
$me = az ad signed-in-user show --query id -o tsv
$kvId = az keyvault show -n $kv --query id -o tsv
az role assignment create --assignee-object-id $me --assignee-principal-type User --role "Key Vault Secrets Officer" --scope $kvId -o none 2>$null
function Set-Secret([string]$Name, [string]$Value, [switch]$KeepExisting) {
    if ($KeepExisting) {
        $existing = az keyvault secret show --vault-name $kv -n $Name --query id -o tsv 2>$null
        if ($existing) { return }
    }
    $file = New-TemporaryFile
    try {
        [IO.File]::WriteAllText($file, $Value, (New-Object Text.UTF8Encoding($false)))
        az keyvault secret set --vault-name $kv -n $Name --file $file -o none
        if ($LASTEXITCODE -ne 0) { throw "Setting secret $Name failed (RBAC can take a minute to apply; re-run)." }
    } finally { Remove-Item $file }
}
$rand = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLower()
Set-Secret "confirmation-secret" $rand -KeepExisting
# The Citadel access contract can write citadel-api-key straight into this vault; an env var overrides it.
if ($env:CITADEL_API_KEY) { Set-Secret "citadel-api-key" $env:CITADEL_API_KEY } else { Set-Secret "citadel-api-key" "not-used" -KeepExisting }
$openAiKey = if ($env:AZURE_OPENAI_API_KEY) { $env:AZURE_OPENAI_API_KEY } elseif ($o.auth -eq "api-key") { $env:CITADEL_API_KEY } else { "not-used" }
if ($o.auth -eq "api-key" -and -not $openAiKey) {
    $openAiKey = az keyvault secret show --vault-name $kv -n citadel-api-key --query value -o tsv
    if (-not $openAiKey -or $openAiKey -eq "not-used") { throw "azureOpenAI.auth is api-key: set `$env:AZURE_OPENAI_API_KEY or `$env:CITADEL_API_KEY." }
}
Set-Secret "azure-openai-api-key" $openAiKey
Set-Secret "azure-realtime-api-key" $(if ($env:AZURE_REALTIME_API_KEY) { $env:AZURE_REALTIME_API_KEY } else { "not-used" })

# ---------------------------------------------------------------- 4. cluster access and ingress certificates
az aks approuting update -g $s.resourceGroup -n $aks --enable-kv --attach-kv $kvId -o none
az aks get-credentials -g $s.resourceGroup -n $aks --overwrite-existing -o none
kubelogin convert-kubeconfig -l azurecli
if ($LASTEXITCODE -ne 0) { throw "kubelogin is required for Entra-enabled AKS (az aks install-cli)." }

# ---------------------------------------------------------------- 5. manifests
$values = @{
    IMAGE = $image; TENANT_ID = $out.tenantId.value; KEYVAULT_NAME = $kv
    WEB_IDENTITY_CLIENT_ID = $out.webIdentityClientId.value; MEMO_IDENTITY_CLIENT_ID = $out.memoIdentityClientId.value
    PUBLIC_HOST = $s.publicHost; TLS_CERT_KEYVAULT_URI = $s.tlsCertKeyVaultUri
    MEMO_MCP_HOST = $s.memoMcpHost; MEMO_TLS_CERT_KEYVAULT_URI = $s.memoTlsCertKeyVaultUri
    MEMO_MCP_PUBLIC_URL = "https://$($s.memoMcpHost)/mcp"
    AZURE_OPENAI_ENDPOINT = $o.endpoint; AZURE_OPENAI_DEPLOYMENT = $o.deployment; AZURE_OPENAI_API_VERSION = $o.apiVersion
    AZURE_OPENAI_AUTH = $o.auth; AZURE_REALTIME_ENDPOINT = $o.realtimeEndpoint; AZURE_REALTIME_DEPLOYMENT = $o.realtimeDeployment
    AZURE_REALTIME_AUTH = $o.realtimeAuth
    ENTRA_CLIENT_ID = $entra.entraClientId; MEMO_MCP_CLIENT_ID = $entra.memoMcpClientId
    ENTRA_GROUP_USERS = $entra.groups.users; ENTRA_GROUP_APPROVERS = $entra.groups.approvers; ENTRA_GROUP_ADMINS = $entra.groups.admins
    ERP_MODE = $c.erpMode; ERP_MCP_URL = $c.erpMcpUrl; ERP_RESOURCE = $c.erpResource
    MEMO_MODE = $c.memoMode; MEMO_MCP_URL = $c.memoMcpUrl; MEMO_BACKEND = $c.memoBackend; SHAREPOINT_SITE_ID = $c.sharePointSiteId
    WORKIQ_MODE = $c.workIqMode; WORKIQ_MCP_URL = $c.workIqMcpUrl
    KNOWLEDGE_MODE = $c.knowledgeMode; SEARCH_ENDPOINT = $out.searchEndpoint.value
}
$rendered = (kubectl kustomize deploy/k8s) -join "`n"
if ($LASTEXITCODE -ne 0) { throw "kustomize render failed." }
foreach ($k in $values.Keys) { $rendered = $rendered.Replace('${' + $k + '}', [string]$values[$k]) }
if ($rendered -match '\$\{[A-Z_]+\}') { throw "Unresolved placeholder in manifests: $($Matches[0])" }

kubectl apply -f deploy/k8s/cluster/nginx-internal.yaml
$rendered | kubectl apply -f -
if ($LASTEXITCODE -ne 0) { throw "kubectl apply failed." }
kubectl -n $out.namespace.value rollout restart deployment/approvals-web deployment/memo-mcp
kubectl -n $out.namespace.value rollout status deployment/approvals-web --timeout=300s
kubectl -n $out.namespace.value rollout status deployment/memo-mcp --timeout=300s

# ---------------------------------------------------------------- 6. smoke test
$ok = $false
foreach ($i in 1..20) {
    try { $r = Invoke-WebRequest "https://$($s.publicHost)/healthz" -UseBasicParsing -TimeoutSec 10; if ($r.StatusCode -eq 200) { $ok = $true; break } } catch { }
    Start-Sleep -Seconds 15
}
$lb = kubectl -n app-routing-system get svc -l app.kubernetes.io/name=nginx-internal -o jsonpath="{.items[0].status.loadBalancer.ingress[0].ip}" 2>$null
Write-Host ""
Write-Host "Image:            $image"
Write-Host "Web / Teams tab:  https://$($s.publicHost)/  (health: $(if ($ok) { 'OK' } else { 'not reachable yet - check DNS for the ingress IP' }))"
Write-Host "Memo MCP backend: https://$($s.memoMcpHost)/mcp on internal IP $lb (publish it through the Citadel publish contract)"
Write-Host "Next: python scripts/build_foundry_iq.py --endpoint $($out.searchEndpoint.value); ./scripts/package-teams-app.ps1 -PublicBaseUrl https://$($s.publicHost) -EntraClientId $($entra.entraClientId)"
