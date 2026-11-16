"""F&O mock MCP server exposing ERP MCP-style tool names over the demo data.

Run:  python -m app.fo_mcp_server   ->  http://127.0.0.1:8765/mcp (streamable HTTP)
Use it from MCP Inspector, Copilot Studio (via a tunnel) or a Foundry agent to mirror the
Dynamics 365 ERP MCP server contract; swap the URL for the real ERP MCP server later.
"""
from __future__ import annotations

import base64

from mcp.server.mcpserver import MCPServer

from . import config, confirm, docanalysis, fo, services
from .store import Store

# Always the local demo data, even when the web app itself runs with ERP_MODE=mcp against this server.
store = Store()

mcp = MCPServer(
    name="fo-mock-erp",
    instructions="Mock of the Dynamics 365 ERP MCP server for the CTSO approvals demo (synthetic data). "
                 "Workflow actions require a confirmation token issued after explicit human confirmation. Never reject invoices.",
)

_METADATA = {
    "Vendors": ["VendorAccount", "Name", "Currency"],
    "PurchaseOrders": ["PurchaseOrderNumber", "VendorAccount", "VendorName", "Currency", "MemoId", "Status", "ApprovedAmount",
                       "UsedAmount", "UnusedAmount", "ProcurementCategory", "ExpenseType", "ServicePeriodFrom", "ServicePeriodTo",
                       "PaymentSchedule"],
    "VendorInvoices": ["InvoiceId", "InvoiceNumber", "VendorAccount", "VendorName", "PurchaseOrder", "InvoiceDate", "ReceivedDate",
                       "Description", "NetAmount", "VAT", "InvoiceTotal", "Currency", "ServicePeriodFrom", "ServicePeriodTo",
                       "MilestoneRef", "Status"],
    "WorkflowWorkItems": ["WorkItemId", "InvoiceId", "Sequence", "Step", "AssignedTo", "Status", "AssignedOn", "DueOn"],
}
_ACTIONS = {
    "VendorInvoiceWorkflowApprove": "approve",
    "VendorInvoiceWorkflowRequestChange": "requestChange",
}


@mcp.tool()
def data_find_entity_type(search: str) -> list[str]:
    """Find entity types matching a search term."""
    s = search.lower()
    return [e for e in _METADATA if s in e.lower()] or list(_METADATA)


@mcp.tool()
def data_get_entity_metadata(entity: str) -> dict:
    """Get the fields of an entity."""
    if entity not in _METADATA:
        raise ValueError(f"Unknown entity {entity}")
    return {"entity": entity, "key": fo.ENTITIES[entity][1], "fields": _METADATA[entity]}


@mcp.tool()
def data_find_entities(entity: str, filters: dict[str, str] | None = None, top: int = 50) -> dict:
    """Find records of an entity using equality filters, e.g. {"PurchaseOrder": "DEMO-PO-0005"}."""
    rows = fo.find_entities(store.read(), entity, filters, top)
    return {"entity": entity, "count": len(rows), "value": [{k: r.get(k) for k in _METADATA[entity]} for r in rows]}


@mcp.tool()
def data_list_attachments(invoice_id: str) -> list[dict]:
    """List attachments of a vendor invoice."""
    inv = fo.find_invoice(store.read(), invoice_id)
    if not inv:
        raise ValueError(f"Invoice {invoice_id} not found")
    return inv["Attachments"]


@mcp.tool()
def data_get_attachment(doc_ref: str) -> dict:
    """Download an attachment as Base64 (mirrors the ERP MCP file support)."""
    doc = store.read()["documents"].get(doc_ref)
    path = docanalysis.doc_path(doc) if doc else None
    if not path or not path.exists():
        raise ValueError(f"Attachment {doc_ref} not found")
    return {"docRef": doc_ref, "contentType": "application/pdf", "base64Content": base64.b64encode(path.read_bytes()).decode()}


@mcp.tool()
def pending_vendor_invoices_assigned_to_me() -> list[dict]:
    """Pending vendor invoices at the CTSO workflow step (mirrors the F&O list page)."""
    return [{k: i.get(k) for k in _METADATA["VendorInvoices"]} for i in fo.pending_invoices(store.read())]


@mcp.tool()
def api_find_actions(search: str = "") -> list[dict]:
    """Find invocable actions."""
    return [{"name": n, "parameters": ["invoiceId", "comment", "confirmationToken"]}
            for n in _ACTIONS if search.lower() in n.lower()]


@mcp.tool()
def api_invoke_action(action: str, invoiceId: str, comment: str, confirmationToken: str) -> dict:
    """Invoke a workflow action on the CTSO work item. Requires a confirmation token bound to the item, action and comment."""
    if action not in _ACTIONS:
        raise ValueError(f"Unknown action {action}. Invoices are never rejected; use VendorInvoiceWorkflowRequestChange.")
    try:
        return store.update(lambda s: fo.workflow_action(s, invoiceId, _ACTIONS[action], comment, confirmationToken,
                                                          config.APPROVER_UPN, services.today()))
    except confirm.ConfirmationError as e:
        return {"error": str(e)}


def main() -> None:
    mcp.run("streamable-http", host=config.APP_HOST, port=config.MCP_PORT)


if __name__ == "__main__":
    main()
