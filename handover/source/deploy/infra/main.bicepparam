using 'main.bicep'

param prefix = 'cbdappr'
param env = 'prod'
param location = 'uaenorth'
param namespace = 'cbd-approvals'

// Spoke subnet peered to the Citadel hub so the pods reach the AI gateway privately. Empty = AKS-managed VNet.
param aksSubnetId = ''
param privateCluster = false
param aksAdminGroupIds = [] // e.g. [ '<object id of the platform admins group>' ]

param deploySearch = true
param searchSku = 'basic'

// Only when the app calls Azure OpenAI directly with Entra ID (not through the Citadel gateway key).
param openAiResourceId = ''
