using '../../../main.bicep'

// ============================================================================
// Citadel Publish Contract - CBD CTSO Approvals Agent tools (MCP)
// ============================================================================
// Copy to <citadel-repo>/bicep/infra/citadel-publish-contracts/contracts/cbd-ctso-approvals/prod/main.bicepparam
// and deploy with:
//   az deployment sub create --name publish-cbd-ctso-approvals-prod --location <region> \
//     --template-file bicep/infra/citadel-publish-contracts/main.bicep \
//     --parameters bicep/infra/citadel-publish-contracts/contracts/cbd-ctso-approvals/prod/main.bicepparam
//
// All three tools use delegated (on-behalf-of) user tokens issued for the BACKEND audience. The agent sends
//   api-key: <access contract key>                 -> validated by the gateway (subscriptionRequired)
//   Authorization: Bearer <OBO token for backend>  -> forwarded unchanged to the backend (authType 'none')
// Keep per-product JWT validation in the security-handler fragment OFF for this product, or validate a different
// header, otherwise the gateway would reject the backend-audience token. MCP responses stream: no response-body
// policies (see the publish contract guide).
// ============================================================================

param apim = {
  subscriptionId: '<citadel-subscription-id>'
  resourceGroupName: '<citadel-resource-group>'
  name: '<citadel-apim-name>'
}

param managedIdentityClientId = ''
param configureCircuitBreaker = true
param useAssetTypePathPrefix = true

param apiCenter = {
  subscriptionId: ''
  resourceGroupName: ''
  serviceName: '' // e.g. 'apic-aihub-prod' to register the tools in the AI registry
  workspaceName: 'default'
}

param publishAssets = [
  // --------------------------------------------------------------------------
  // Work IQ MCP (Microsoft-hosted). Endpoint: {gateway}/mcp/workiq-mcp
  // Token audience: api://workiq.svc.cloud.microsoft (scope WorkIQAgent.Ask). Public HTTPS backend.
  // --------------------------------------------------------------------------
  {
    assetType: 'mcp-existing'
    name: 'workiq-mcp'
    displayName: 'Work IQ (Microsoft 365) MCP'
    description: 'Microsoft 365 work context (mail, meetings, Teams chats, files) for the signed-in user through Work IQ retrieve.'
    path: 'workiq-mcp'
    transportType: 'streamable'
    subscriptionRequired: true
    subscriptionKeyHeaderName: 'api-key'
    metadata: {
      version: '1.0.0'
      owner: 'CBD Technology - AI Platform'
      contactEmail: '<ai-platform@cbd.example>'
      compliance: [ 'Internal' ]
      classification: 'confidential'
    }
    backend: {
      url: 'https://workiq.svc.cloud.microsoft/mcp'
      authType: 'none'
    }
    publishToApiCenter: false
    apiCenter: { environmentName: 'mcp-prod', lifecycleStage: 'production', customProperties: { Vendor: 'Microsoft', Type: 'AI Gateway' } }
  }
  // --------------------------------------------------------------------------
  // Dynamics 365 ERP MCP (finance and operations). Endpoint: {gateway}/mcp/d365-erp-mcp
  // Token audience: https://<environment>.operations.dynamics.com (delegated mcp.tools). The client ID of the
  // agent app registration must be listed under Allowed MCP clients in F&O.
  // --------------------------------------------------------------------------
  {
    assetType: 'mcp-existing'
    name: 'd365-erp-mcp'
    displayName: 'Dynamics 365 ERP MCP (F&O)'
    description: 'Dynamics 365 finance and operations data, form and action tools (vendor invoices, POs, workflow) as the signed-in user.'
    path: 'd365-erp-mcp'
    transportType: 'streamable'
    subscriptionRequired: true
    subscriptionKeyHeaderName: 'api-key'
    metadata: {
      version: '1.0.0'
      owner: 'CBD Technology - ERP'
      contactEmail: '<erp-team@cbd.example>'
      compliance: [ 'Internal' ]
      classification: 'confidential'
    }
    backend: {
      url: 'https://<environment>.operations.dynamics.com/mcp'
      authType: 'none'
      circuitBreaker: { failureCount: 5, failureInterval: 'PT1M', tripDuration: 'PT30S', acceptRetryAfter: true }
    }
    publishToApiCenter: false
    apiCenter: { environmentName: 'mcp-prod', lifecycleStage: 'production', customProperties: { Vendor: 'Microsoft', Type: 'AI Gateway' } }
  }
  // --------------------------------------------------------------------------
  // Memo portal MCP (built for this solution, runs on AKS behind the internal ingress).
  // Endpoint: {gateway}/mcp/memo-portal-mcp. Token audience: api://<memo-mcp-client-id> (Memos.ReadWrite or
  // app role Memos.Read.All). The gateway must reach the internal ingress IP (VNet peering / private DNS).
  // --------------------------------------------------------------------------
  {
    assetType: 'mcp-existing'
    name: 'memo-portal-mcp'
    displayName: 'CBD Memo Portal MCP'
    description: 'Memo portal (SharePoint) memos, PO lines, approval history, VCR register, attachments and the CTSO decision.'
    path: 'memo-portal-mcp'
    transportType: 'streamable'
    subscriptionRequired: true
    subscriptionKeyHeaderName: 'api-key'
    metadata: {
      version: '1.0.0'
      owner: 'CBD Technology - AI Platform'
      contactEmail: '<ai-platform@cbd.example>'
      compliance: [ 'Internal' ]
      classification: 'confidential'
    }
    backend: {
      url: 'https://<memo-mcp-internal-host>/mcp'
      authType: 'none'
    }
    publishToApiCenter: false
    apiCenter: { environmentName: 'mcp-prod', lifecycleStage: 'production', customProperties: { Vendor: 'Internal', Type: 'AI Gateway' } }
  }
]
