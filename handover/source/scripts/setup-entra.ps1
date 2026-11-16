<#
.SYNOPSIS
  Configures Microsoft Entra ID for the CTSO Approvals Agent: app registrations, scopes, app roles, security groups,
  pre-authorised Teams clients, downstream permissions (Work IQ, Dynamics 365 ERP MCP, memo portal MCP, Graph),
  workload identity federation for AKS and admin consent.

.DESCRIPTION
  Idempotent: re-running updates the existing objects. Requires Azure CLI signed in to the customer tenant as a user
  who can create applications and groups and grant tenant-wide admin consent (Cloud Application Administrator plus
  Groups Administrator, or Global Administrator for the consent step).

  Creates / updates:
    1. "CBD CTSO Approvals"   - web app + Teams tab SSO. Scope access_as_user, app roles Approvals.User / Approver / Admin.
    2. "CBD Memo Portal MCP"  - memo portal MCP server. Scope Memos.ReadWrite (delegated), app role Memos.Read.All (nightly).
    3. Security groups (or uses the ones you pass) and assigns them to the app roles. Assignment is required to sign in.
    4. Federated credentials so the AKS service accounts approvals-web and memo-mcp can act as these apps (no secrets).

.EXAMPLE
  ./scripts/setup-entra.ps1 -PublicHost approvals.cbd.example -AksOidcIssuer https://uaenorth.oic.prod-aks.azure.com/<tenant>/<guid>/ `
      -ErpEnvironmentUrl https://cbd.operations.dynamics.com -EnableWorkIQ
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PublicHost,
    [string]$AksOidcIssuer = "",
    [string]$Namespace = "cbd-approvals",
    [string]$AppName = "CBD CTSO Approvals",
    [string]$MemoAppName = "CBD Memo Portal MCP",
    [string]$UsersGroupId = "",
    [string]$ApproversGroupId = "",
    [string]$AdminsGroupId = "",
    [string]$GroupPrefix = "SG-CTSO-Approvals",
    [string]$ErpEnvironmentUrl = "",
    [switch]$EnableWorkIQ,
    [switch]$SkipConsent,
    [string]$OutFile = "deploy/entra.outputs.json"
)
$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
$tenant = az account show --query tenantId -o tsv
if (-not $tenant) { throw "Sign in first: az login --tenant <customer-tenant-id>" }
Write-Host "Tenant $tenant" -ForegroundColor Cyan

$GRAPH = "https://graph.microsoft.com/v1.0"
$GRAPH_APP = "00000003-0000-0000-c000-000000000000"
$WORKIQ_APP = "fdcc1f02-fc51-4226-8753-f668596af7f7"
$WORKIQ_ASK = "0b1715fd-f4bf-4c63-b16d-5be31f9847c2"
$DYNAMICS_ERP_APP = "00000015-0000-0000-c000-000000000000"
# Teams / Microsoft 365 / Outlook clients that may request the SSO token silently (Teams tab SSO requirements).
$TEAMS_CLIENTS = @("1fec8e78-bce4-4aaf-ab1b-5451cc387264", "5e3ce6c0-2b1f-4285-8d4b-75ee78787346", "4765445b-32c6-49b0-83e6-1d93765276ca",
                   "0ec893e0-5785-4de6-99da-4ed124e5296c", "d3590ed6-52b3-4102-aeff-aad2292ab01c", "bc59ab01-8403-45c6-8796-ac3ef710b3e3",
                   "27922004-5251-4030-b22d-91ecd9a37ea4")

function Invoke-Graph([string]$Method, [string]$Uri, $Body = $null) {
    $azArgs = @("rest", "--method", $Method, "--uri", $Uri, "--headers", "Content-Type=application/json")
    $file = $null
    if ($null -ne $Body) {
        $file = Join-Path ([IO.Path]::GetTempPath()) "graph-$([guid]::NewGuid().ToString('N')).json"
        # UTF-8 without BOM: az rest rejects a BOM in the body.
        [IO.File]::WriteAllText($file, ($Body | ConvertTo-Json -Depth 20 -Compress), (New-Object Text.UTF8Encoding($false)))
        $azArgs += @("--body", "@$file")
    }
    try {
        $out = az @azArgs
        if ($LASTEXITCODE -ne 0) { throw "Graph $Method $Uri failed" }
        if ($out) { return ($out | Out-String | ConvertFrom-Json) }
    } finally { if ($file) { Remove-Item $file -ErrorAction SilentlyContinue } }
}

function Get-Filter([string]$Expression) { return "`$filter=" + [uri]::EscapeDataString($Expression) }

function Get-OrCreateApp([string]$Name) {
    $found = Invoke-Graph GET "$GRAPH/applications?$(Get-Filter "displayName eq '$Name'")&`$select=id,appId,api,appRoles"
    if ($found.value.Count -gt 0) { return $found.value[0] }
    Write-Host "Creating app registration '$Name'" -ForegroundColor Cyan
    return Invoke-Graph POST "$GRAPH/applications" @{ displayName = $Name; signInAudience = "AzureADMyOrg" }
}

function Get-OrCreateSp([string]$AppId) {
    $sp = Invoke-Graph GET "$GRAPH/servicePrincipals?$(Get-Filter "appId eq '$AppId'")&`$select=id,appId,appRoles,oauth2PermissionScopes"
    if ($sp.value.Count -gt 0) { return $sp.value[0] }
    return Invoke-Graph POST "$GRAPH/servicePrincipals" @{ appId = $AppId }
}

function StableId([string]$Seed) {
    # Deterministic GUIDs keep scope and role IDs unchanged across re-runs.
    $md5 = [Security.Cryptography.MD5]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($Seed))
    return ([guid]::new($md5)).ToString()
}

function Get-ScopeId([string]$ResourceAppId, [string]$Value) {
    $sp = Invoke-Graph GET "$GRAPH/servicePrincipals?$(Get-Filter "appId eq '$ResourceAppId'")&`$select=oauth2PermissionScopes,appRoles"
    if ($sp.value.Count -eq 0) { return $null }
    return ($sp.value[0].oauth2PermissionScopes | Where-Object value -eq $Value | Select-Object -First 1).id
}

function Get-AppRoleId([string]$ResourceAppId, [string]$Value) {
    $sp = Invoke-Graph GET "$GRAPH/servicePrincipals?$(Get-Filter "appId eq '$ResourceAppId'")&`$select=appRoles"
    return ($sp.value[0].appRoles | Where-Object value -eq $Value | Select-Object -First 1).id
}

function Set-Fic([string]$AppObjectId, [string]$Name, [string]$Subject) {
    if (-not $AksOidcIssuer) { return }
    $existing = Invoke-Graph GET "$GRAPH/applications/$AppObjectId/federatedIdentityCredentials"
    $body = @{ name = $Name; issuer = $AksOidcIssuer; subject = $Subject; audiences = @("api://AzureADTokenExchange");
               description = "AKS workload identity ($Subject)" }
    $hit = $existing.value | Where-Object name -eq $Name
    if ($hit) { Invoke-Graph PATCH "$GRAPH/applications/$AppObjectId/federatedIdentityCredentials/$($hit.id)" @{ issuer = $AksOidcIssuer; subject = $Subject } | Out-Null }
    else { Invoke-Graph POST "$GRAPH/applications/$AppObjectId/federatedIdentityCredentials" $body | Out-Null }
    Write-Host "  federated credential $Name -> $Subject"
}

function Get-OrCreateGroup([string]$Id, [string]$Name, [string]$Description) {
    if ($Id) { return Invoke-Graph GET "$GRAPH/groups/$Id`?`$select=id,displayName" }
    $found = Invoke-Graph GET "$GRAPH/groups?$(Get-Filter "displayName eq '$Name'")&`$select=id,displayName"
    if ($found.value.Count -gt 0) { return $found.value[0] }
    Write-Host "Creating security group '$Name'" -ForegroundColor Cyan
    return Invoke-Graph POST "$GRAPH/groups" @{ displayName = $Name; description = $Description; mailEnabled = $false;
                                               mailNickname = ($Name -replace '[^A-Za-z0-9]', ''); securityEnabled = $true }
}

function Grant-AppRole([string]$SpId, [string]$PrincipalId, [string]$RoleId) {
    $existing = Invoke-Graph GET "$GRAPH/servicePrincipals/$SpId/appRoleAssignedTo?`$top=999"
    if ($existing.value | Where-Object { $_.principalId -eq $PrincipalId -and $_.appRoleId -eq $RoleId }) { return }
    Invoke-Graph POST "$GRAPH/servicePrincipals/$SpId/appRoleAssignedTo" @{ principalId = $PrincipalId; resourceId = $SpId; appRoleId = $RoleId } | Out-Null
}

# ---------------------------------------------------------------- 1. memo portal MCP server app
$memo = Get-OrCreateApp $MemoAppName
$memoScopeId = StableId "$($memo.appId)/Memos.ReadWrite"
$memoRoleId = StableId "$($memo.appId)/Memos.Read.All"
$graphSitesReadWrite = Get-ScopeId $GRAPH_APP "Sites.ReadWrite.All"
$graphSitesSelectedApp = Get-AppRoleId $GRAPH_APP "Sites.Selected"
Invoke-Graph PATCH "$GRAPH/applications/$($memo.id)" @{
    identifierUris = @("api://$($memo.appId)")
    api = @{ requestedAccessTokenVersion = 2; oauth2PermissionScopes = @(@{
        id = $memoScopeId; value = "Memos.ReadWrite"; type = "Admin"; isEnabled = $true
        adminConsentDisplayName = "Read memos and record CTSO decisions"; adminConsentDescription = "Read memo portal items and record the CTSO decision as the signed-in approver."
        userConsentDisplayName = "Read memos and record your decisions"; userConsentDescription = "Read memo portal items and record your approval decisions." }) }
    appRoles = @(@{ id = $memoRoleId; value = "Memos.Read.All"; displayName = "Read all memos (nightly review)"; isEnabled = $true
                    description = "Read-only access to memos for the nightly review job."; allowedMemberTypes = @("Application") })
    requiredResourceAccess = @(@{ resourceAppId = $GRAPH_APP; resourceAccess = @(
        @{ id = $graphSitesReadWrite; type = "Scope" }, @{ id = $graphSitesSelectedApp; type = "Role" }) })
} | Out-Null
$memoSp = Get-OrCreateSp $memo.appId
Set-Fic $memo.id "aks-memo-mcp" "system:serviceaccount:${Namespace}:memo-mcp"
Write-Host "Memo portal MCP app: $($memo.appId)" -ForegroundColor Green

# ---------------------------------------------------------------- 2. web app / Teams tab app
$app = Get-OrCreateApp $AppName
$scopeId = StableId "$($app.appId)/access_as_user"
$roleIds = @{ "Approvals.User" = (StableId "$($app.appId)/Approvals.User"); "Approvals.Approver" = (StableId "$($app.appId)/Approvals.Approver");
              "Approvals.Admin" = (StableId "$($app.appId)/Approvals.Admin") }
$access = @(
    @{ resourceAppId = $GRAPH_APP; resourceAccess = @(@{ id = (Get-ScopeId $GRAPH_APP "User.Read"); type = "Scope" }) },
    @{ resourceAppId = $memo.appId; resourceAccess = @(@{ id = $memoScopeId; type = "Scope" }, @{ id = $memoRoleId; type = "Role" }) }
)
if ($EnableWorkIQ) {
    if (-not (Invoke-Graph GET "$GRAPH/servicePrincipals?$(Get-Filter "appId eq '$WORKIQ_APP'")&`$select=id").value) {
        Write-Host "Enabling Work IQ in the tenant (service principal $WORKIQ_APP)" -ForegroundColor Cyan
        Invoke-Graph POST "$GRAPH/servicePrincipals" @{ appId = $WORKIQ_APP } | Out-Null
    }
    $access += @{ resourceAppId = $WORKIQ_APP; resourceAccess = @(@{ id = $WORKIQ_ASK; type = "Scope" }) }
}
if ($ErpEnvironmentUrl) {
    $mcpTools = Get-ScopeId $DYNAMICS_ERP_APP "mcp.tools"
    if ($mcpTools) { $access += @{ resourceAppId = $DYNAMICS_ERP_APP; resourceAccess = @(@{ id = $mcpTools; type = "Scope" }) } }
    else { Write-Warning "Dynamics ERP 'mcp.tools' permission not found in this tenant. Add it in the portal: API permissions > Dynamics ERP > mcp.tools." }
}
$roles = @(
    @{ v = "Approvals.User"; n = "Approvals user"; d = "Can open the approvals dashboard, chat with the agent and read briefs." },
    @{ v = "Approvals.Approver"; n = "Approver"; d = "Can prepare and sign decisions (CTSO and delegates)." },
    @{ v = "Approvals.Admin"; n = "Rules administrator"; d = "Can change the rule set, CTSO checklist and thresholds." }
) | ForEach-Object { @{ id = $roleIds[$_.v]; value = $_.v; displayName = $_.n; description = $_.d; isEnabled = $true; allowedMemberTypes = @("User") } }
Invoke-Graph PATCH "$GRAPH/applications/$($app.id)" @{
    identifierUris = @("api://$PublicHost/$($app.appId)")
    web = @{ redirectUris = @("https://$PublicHost/auth/callback"); implicitGrantSettings = @{ enableAccessTokenIssuance = $false; enableIdTokenIssuance = $false } }
    api = @{ requestedAccessTokenVersion = 2
             oauth2PermissionScopes = @(@{ id = $scopeId; value = "access_as_user"; type = "User"; isEnabled = $true
                 adminConsentDisplayName = "Use the CTSO Approvals Agent"; adminConsentDescription = "Lets Teams and the web app call the CTSO Approvals Agent as the signed-in user."
                 userConsentDisplayName = "Use the CTSO Approvals Agent"; userConsentDescription = "Lets Teams call the CTSO Approvals Agent as you." })
             preAuthorizedApplications = @($TEAMS_CLIENTS | ForEach-Object { @{ appId = $_; delegatedPermissionIds = @($scopeId) } }) }
    appRoles = $roles
    requiredResourceAccess = $access
} | Out-Null
$sp = Get-OrCreateSp $app.appId
# Only users assigned (through the security groups) can sign in.
Invoke-Graph PATCH "$GRAPH/servicePrincipals/$($sp.id)" @{ appRoleAssignmentRequired = $true; tags = @("WindowsAzureActiveDirectoryIntegratedApp") } | Out-Null
Set-Fic $app.id "aks-approvals-web" "system:serviceaccount:${Namespace}:approvals-web"
# Pre-authorise the web app on the memo MCP API so on-behalf-of needs no extra consent prompt.
Invoke-Graph PATCH "$GRAPH/applications/$($memo.id)" @{ api = @{ requestedAccessTokenVersion = 2;
    oauth2PermissionScopes = (Invoke-Graph GET "$GRAPH/applications/$($memo.id)?`$select=api").api.oauth2PermissionScopes;
    preAuthorizedApplications = @(@{ appId = $app.appId; delegatedPermissionIds = @($memoScopeId) }) } } | Out-Null
# The nightly job reads memos app-only.
Grant-AppRole $memoSp.id $sp.id $memoRoleId
Write-Host "Web / Teams app: $($app.appId) (api://$PublicHost/$($app.appId))" -ForegroundColor Green

# ---------------------------------------------------------------- 3. security groups -> app roles
$gUsers = Get-OrCreateGroup $UsersGroupId "$GroupPrefix-Users" "Can use the CTSO Approvals Agent (read-only)."
$gApprovers = Get-OrCreateGroup $ApproversGroupId "$GroupPrefix-Approvers" "CTSO and delegates: can sign memo and invoice decisions."
$gAdmins = Get-OrCreateGroup $AdminsGroupId "$GroupPrefix-Admins" "Rules administrators of the CTSO Approvals Agent."
Grant-AppRole $sp.id $gUsers.id $roleIds["Approvals.User"]
Grant-AppRole $sp.id $gApprovers.id $roleIds["Approvals.Approver"]
Grant-AppRole $sp.id $gAdmins.id $roleIds["Approvals.Admin"]
Write-Host "Groups: users $($gUsers.id), approvers $($gApprovers.id), admins $($gAdmins.id)" -ForegroundColor Green

# ---------------------------------------------------------------- 4. admin consent
if (-not $SkipConsent) {
    foreach ($id in @($memo.appId, $app.appId)) {
        az ad app permission admin-consent --id $id
        if ($LASTEXITCODE -ne 0) { Write-Warning "Admin consent for $id failed; a Global or Privileged Role Administrator must grant it in Entra ID > App registrations > API permissions." }
    }
}

$out = [ordered]@{
    tenantId = $tenant; publicHost = $PublicHost
    entraClientId = $app.appId; entraAppIdUri = "api://$PublicHost/$($app.appId)"
    memoMcpClientId = $memo.appId; memoMcpScope = "api://$($memo.appId)/Memos.ReadWrite"
    groups = [ordered]@{ users = $gUsers.id; approvers = $gApprovers.id; admins = $gAdmins.id }
    workIQ = [bool]$EnableWorkIQ; erpEnvironmentUrl = $ErpEnvironmentUrl
}
[IO.File]::WriteAllText((Join-Path $root $OutFile), ($out | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
Write-Host "Saved $OutFile (no secrets)." -ForegroundColor Green
Write-Host @"
Remaining manual steps (see the handover document):
  - Dynamics 365: add $($app.appId) under System administration > Setup > Allowed MCP clients, and (nightly job) under
    Microsoft Entra ID applications mapped to a read-only service user.
  - SharePoint: grant $($memo.appId) 'read' on the memo portal site (Sites.Selected) for the nightly review.
  - Work IQ: Copilot Credits billing / spending policy and Work IQ MCP policy in the Microsoft 365 admin center.
  - Teams: upload the app package (scripts/package-teams-app.ps1) and limit availability to the groups above.
"@
