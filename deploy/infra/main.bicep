// CTSO Approvals Agent - Azure infrastructure on AKS (resource-group scope).
// Creates: Log Analytics, ACR, AKS (workload identity, Key Vault CSI, app routing, Cilium), workload identities with
// federated credentials, Key Vault (RBAC), Azure AI Search for Foundry IQ, and the role assignments the app needs.
// Azure OpenAI is customer-provided (directly or through the Citadel gateway) and is not created here.

targetScope = 'resourceGroup'

@description('Short prefix for resource names, e.g. cbdappr')
@minLength(3)
@maxLength(10)
param prefix string

@description('Environment code, e.g. dev, uat, prod')
@maxLength(5)
param env string = 'prod'

param location string = resourceGroup().location

@description('Kubernetes namespace used by the manifests in deploy/k8s')
param namespace string = 'cbd-approvals'

@description('Existing subnet for AKS nodes (spoke VNet peered to the Citadel hub). Empty = AKS-managed VNet.')
param aksSubnetId string = ''

@description('Private API server (recommended in production; deploy from a network that can reach it).')
param privateCluster bool = false

@description('Entra group object IDs that get AKS RBAC Cluster Admin.')
param aksAdminGroupIds array = []

param systemNodeVmSize string = 'Standard_D4ds_v5'
param userNodeVmSize string = 'Standard_D4ds_v5'
param userNodeCount int = 2

@description('Create Azure AI Search for Foundry IQ. Set false to use an existing service (grant roles manually).')
param deploySearch bool = true
param searchSku string = 'basic'

@description('Resource ID of the customer Azure OpenAI / AI Services account, to grant the web identity Cognitive Services OpenAI User. Empty when the app uses the Citadel gateway with an access-contract key.')
param openAiResourceId string = ''

param tags object = {
  workload: 'ctso-approvals-agent'
  environment: env
}

var suffix = uniqueString(resourceGroup().id, prefix, env)
var names = {
  logs: 'log-${prefix}-${env}'
  acr: toLower(take('acr${prefix}${env}${suffix}', 50))
  aks: 'aks-${prefix}-${env}'
  kv: take('kv-${prefix}-${env}-${take(suffix, 6)}', 24)
  search: 'srch-${prefix}-${env}-${take(suffix, 6)}'
  idWeb: 'id-${prefix}-${env}-web'
  idMemo: 'id-${prefix}-${env}-memo-mcp'
}

// ---------------------------------------------------------------- monitoring
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.logs
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 90
  }
}

// ---------------------------------------------------------------- registry
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: names.acr
  location: location
  tags: tags
  sku: { name: 'Standard' }
  properties: {
    adminUserEnabled: false
  }
}

// ---------------------------------------------------------------- AKS
resource aks 'Microsoft.ContainerService/managedClusters@2024-09-01' = {
  name: names.aks
  location: location
  tags: tags
  identity: { type: 'SystemAssigned' }
  sku: { name: 'Base', tier: 'Standard' }
  properties: {
    dnsPrefix: '${prefix}-${env}'
    enableRBAC: true
    disableLocalAccounts: true
    aadProfile: {
      managed: true
      enableAzureRBAC: true
      adminGroupObjectIDs: aksAdminGroupIds
      tenantID: subscription().tenantId
    }
    apiServerAccessProfile: {
      enablePrivateCluster: privateCluster
    }
    oidcIssuerProfile: { enabled: true }
    securityProfile: {
      workloadIdentity: { enabled: true }
      imageCleaner: { enabled: true, intervalHours: 168 }
    }
    networkProfile: {
      networkPlugin: 'azure'
      networkPluginMode: 'overlay'
      networkDataplane: 'cilium'
      networkPolicy: 'cilium'
      loadBalancerSku: 'standard'
      outboundType: 'loadBalancer'
    }
    ingressProfile: {
      webAppRouting: { enabled: true }
    }
    autoUpgradeProfile: {
      upgradeChannel: 'patch'
      nodeOSUpgradeChannel: 'NodeImage'
    }
    addonProfiles: {
      azureKeyvaultSecretsProvider: {
        enabled: true
        config: { enableSecretRotation: 'true', rotationPollInterval: '2m' }
      }
      omsagent: {
        enabled: true
        config: { logAnalyticsWorkspaceResourceID: logs.id }
      }
    }
    agentPoolProfiles: [
      {
        name: 'system'
        mode: 'System'
        vmSize: systemNodeVmSize
        count: 2
        osType: 'Linux'
        osSKU: 'AzureLinux'
        type: 'VirtualMachineScaleSets'
        availabilityZones: [ '1', '2', '3' ]
        vnetSubnetID: empty(aksSubnetId) ? null : aksSubnetId
        nodeTaints: [ 'CriticalAddonsOnly=true:NoSchedule' ]
      }
      {
        name: 'apps'
        mode: 'User'
        vmSize: userNodeVmSize
        count: userNodeCount
        osType: 'Linux'
        osSKU: 'AzureLinux'
        type: 'VirtualMachineScaleSets'
        availabilityZones: [ '1', '2', '3' ]
        vnetSubnetID: empty(aksSubnetId) ? null : aksSubnetId
      }
    ]
  }
}

// ---------------------------------------------------------------- workload identities
resource idWeb 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: names.idWeb
  location: location
  tags: tags
}

resource idMemo 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: names.idMemo
  location: location
  tags: tags
}

// The web app and the nightly job share the web identity; the memo MCP server has its own.
resource ficWeb 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: idWeb
  name: 'aks-approvals-web'
  properties: {
    issuer: aks.properties.oidcIssuerProfile.issuerURL
    subject: 'system:serviceaccount:${namespace}:approvals-web'
    audiences: [ 'api://AzureADTokenExchange' ]
  }
}

resource ficMemo 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: idMemo
  name: 'aks-memo-mcp'
  properties: {
    issuer: aks.properties.oidcIssuerProfile.issuerURL
    subject: 'system:serviceaccount:${namespace}:memo-mcp'
    audiences: [ 'api://AzureADTokenExchange' ]
  }
  dependsOn: [ ficWeb ] // federated credentials on one tenant are written sequentially
}

// ---------------------------------------------------------------- Key Vault
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: names.kv
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: true
    publicNetworkAccess: 'Enabled' // switch to Disabled + private endpoint per the bank's landing zone policy
  }
}

// ---------------------------------------------------------------- Azure AI Search (Foundry IQ)
resource search 'Microsoft.Search/searchServices@2023-11-01' = if (deploySearch) {
  name: names.search
  location: location
  tags: tags
  sku: { name: searchSku }
  properties: {
    replicaCount: 1
    partitionCount: 1
    semanticSearch: 'standard'
    disableLocalAuth: true
    publicNetworkAccess: 'enabled'
  }
}

// ---------------------------------------------------------------- role assignments
var roles = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  kvSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  openAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
}

resource kubeletAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, aks.id, roles.acrPull)
  properties: {
    principalId: aks.properties.identityProfile.kubeletidentity.objectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull)
  }
}

resource webKv 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, idWeb.id, roles.kvSecretsUser)
  properties: {
    principalId: idWeb.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser)
  }
}

resource memoKv 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, idMemo.id, roles.kvSecretsUser)
  properties: {
    principalId: idMemo.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.kvSecretsUser)
  }
}

resource webSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deploySearch) {
  scope: search
  name: guid(names.search, idWeb.id, roles.searchIndexDataReader)
  properties: {
    principalId: idWeb.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchIndexDataReader)
  }
}

module openAiRole 'openai-role.bicep' = if (!empty(openAiResourceId)) {
  name: 'openai-role-${env}'
  scope: resourceGroup(split(openAiResourceId, '/')[2], split(openAiResourceId, '/')[4])
  params: {
    accountName: last(split(openAiResourceId, '/'))
    principalId: idWeb.properties.principalId
    roleDefinitionGuid: roles.openAiUser
  }
}

// ---------------------------------------------------------------- outputs (consumed by scripts/deploy-aks.ps1)
output aksName string = aks.name
output acrLoginServer string = acr.properties.loginServer
output acrName string = acr.name
output oidcIssuerUrl string = aks.properties.oidcIssuerProfile.issuerURL
output webIdentityClientId string = idWeb.properties.clientId
output memoIdentityClientId string = idMemo.properties.clientId
output keyVaultName string = kv.name
output keyVaultUri string = kv.properties.vaultUri
output searchEndpoint string = deploySearch ? 'https://${names.search}.search.windows.net' : ''
output tenantId string = subscription().tenantId
output namespace string = namespace
