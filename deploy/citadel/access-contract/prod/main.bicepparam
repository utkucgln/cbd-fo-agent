using '../../../main.bicep'

// ============================================================================
// Citadel Access Contract - CBD CTSO Approvals Agent (prod)
// ============================================================================
// Copy to <citadel-repo>/bicep/infra/citadel-access-contracts/contracts/cbd-ctso-approvals/prod/main.bicepparam
// after the publish contract is deployed, then:
//   az deployment sub create --name access-cbd-ctso-approvals-prod --location <region> \
//     --template-file bicep/infra/citadel-access-contracts/main.bicep \
//     --parameters bicep/infra/citadel-access-contracts/contracts/cbd-ctso-approvals/prod/main.bicepparam
//
// One MULTI product grants the LLM API and the three MCP tools with ONE subscription key. The key is written as
// 'citadel-api-key' into the agent's own Key Vault, which the AKS pods read through the Secrets Store CSI driver
// (CITADEL_API_KEY, and AZURE_OPENAI_API_KEY when AZURE_OPENAI_AUTH=api-key).
// Voice (gpt-realtime over WebRTC) and Foundry IQ (Azure AI Search) are called directly with workload identity.
// ============================================================================

param apim = {
  subscriptionId: '<citadel-subscription-id>'
  resourceGroupName: '<citadel-resource-group>'
  name: '<citadel-apim-name>'
}

param useTargetAzureKeyVault = true
param keyVault = {
  subscriptionId: '<agent-subscription-id>'
  resourceGroupName: 'rg-cbd-approvals-prod'
  name: '<kv name from deploy/infra outputs (keyVaultName)>'
}

param useCase = {
  businessUnit: 'Technology'
  useCaseName: 'CTSOApprovals'
  environment: 'PROD'
}

// API names must match the gateway: the LLM API of the hub and the asset names of the publish contract.
param apiNameMapping = {
  MULTI: [ 'azure-openai-api', 'workiq-mcp', 'd365-erp-mcp', 'memo-portal-mcp' ]
}

param services = [
  {
    code: 'MULTI'
    apiKeySecretName: 'citadel-api-key'
    assetEndpoints: [
      { apiName: 'azure-openai-api', endpointSecretName: 'citadel-llm-endpoint' }
      { apiName: 'workiq-mcp', endpointSecretName: 'citadel-workiq-mcp-endpoint' }
      { apiName: 'd365-erp-mcp', endpointSecretName: 'citadel-erp-mcp-endpoint' }
      { apiName: 'memo-portal-mcp', endpointSecretName: 'citadel-memo-mcp-endpoint' }
    ]
    // Optional: per-product token and request limits (see the access contract policy guide). Empty = hub default.
    policyXml: ''
  }
]

param productTerms = 'CBD internal use only: CTSO approvals agent. Decisions run as the signed-in approver and are audited.'

param useTargetFoundry = false
param foundry = {
  subscriptionId: '00000000-0000-0000-0000-000000000000'
  resourceGroupName: 'unused'
  accountName: 'unused'
  projectName: 'unused'
}
param foundryConfig = {}
