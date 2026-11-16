"""Mock of D365 F&O vendor invoice approval (entities mirror the real names where possible)."""
from __future__ import annotations

from datetime import date

from . import confirm, rules

ENTITIES = {
    "Vendors": ("vendors", "VendorAccount"),
    "PurchaseOrders": ("purchaseOrders", "PurchaseOrderNumber"),
    "VendorInvoices": ("invoices", "InvoiceId"),
    "WorkflowWorkItems": ("workItems", "WorkItemId"),
}


def invoice_route(total_aed: float) -> list[str]:
    """Threshold-based invoice workflow (Invoice guide p3); thresholds are admin-configurable."""
    steps = ["BU1", "BU2", "AP", "ITFin"]
    if total_aed >= rules.param("invoiceCtsoMinAed"):
        steps += ["HOIT", "CTSO"]
    if total_aed >= rules.param("cfoAboveAed"):
        steps += ["HOFC", "CFO"]
    if total_aed >= rules.param("ceoAboveAed"):
        steps += ["CEO"]
    return steps


def find_entities(state: dict, entity: str, filters: dict | None = None, top: int = 50) -> list[dict]:
    if entity not in ENTITIES:
        raise ValueError(f"Unknown entity '{entity}'. Known: {sorted(ENTITIES)}")
    rows = state[ENTITIES[entity][0]]
    for k, v in (filters or {}).items():
        rows = [r for r in rows if str(r.get(k, "")).lower() == str(v).lower()]
    return rows[: max(1, min(top, 500))]


def find_invoice(state: dict, key: str) -> dict | None:
    k = key.strip().upper()
    for inv in state["invoices"]:
        if inv["InvoiceId"].upper() == k or inv["InvoiceNumber"].upper() == k:
            return inv
    return None


def find_po(state: dict, po_number: str | None) -> dict | None:
    return next((p for p in state["purchaseOrders"] if po_number and p["PurchaseOrderNumber"] == po_number), None)


def find_vendor(state: dict, name_or_account: str) -> dict | None:
    k = name_or_account.strip().lower()
    return next((v for v in state["vendors"] if v["Name"].lower() == k or v["VendorAccount"].lower() == k), None)


def work_items(state: dict, invoice_id: str) -> list[dict]:
    return sorted((w for w in state["workItems"] if w["InvoiceId"] == invoice_id), key=lambda w: w["Sequence"])


def current_step(state: dict, invoice_id: str) -> dict | None:
    return next((w for w in work_items(state, invoice_id) if w["Status"] == "Pending"), None)


def pending_invoices(state: dict, step: str = "CTSO") -> list[dict]:
    out = []
    for inv in state["invoices"]:
        if inv["Status"] == "In review":
            cur = current_step(state, inv["InvoiceId"])
            if cur and cur["Step"] == step:
                out.append(inv)
    return out


def po_history(state: dict, invoice: dict) -> list[dict]:
    """Other invoices on the same PO; for an invoice without a PO, the vendor's other no-PO invoices."""
    po = invoice.get("PurchaseOrder")
    return [i for i in state["invoices"] if i["InvoiceId"] != invoice["InvoiceId"]
            and (i.get("PurchaseOrder") == po if po else not i.get("PurchaseOrder") and i["VendorAccount"] == invoice["VendorAccount"])]


def invoice_view(state: dict, invoice: dict) -> dict:
    po = find_po(state, invoice["PurchaseOrder"])
    return {
        "header": {k: v for k, v in invoice.items() if k != "Attachments"},
        "lines": [{"LineNumber": 1, "Description": invoice["Description"],
                   "ProcurementCategory": po["ProcurementCategory"] if po else None,
                   "Quantity": 1, "Unit": "ea", "Amount": invoice["NetAmount"]}],
        "purchaseOrder": po,
        "attachments": invoice["Attachments"],
        "poInvoiceHistory": [{k: h[k] for k in ("InvoiceId", "InvoiceNumber", "ServicePeriodFrom", "ServicePeriodTo",
                                                "MilestoneRef", "InvoiceTotal", "Status")} for h in po_history(state, invoice)],
        "workflow": work_items(state, invoice["InvoiceId"]),
    }


def workflow_action(state: dict, invoice_id: str, action: str, comment: str, confirmation_token: str,
                    actor: str, today: date) -> dict:
    """Write tool: approve or request change on the CTSO work item. 'Reject' is never allowed."""
    confirm.validate_action("invoice", action)
    invoice = find_invoice(state, invoice_id)
    if not invoice:
        raise ValueError(f"Invoice {invoice_id} not found.")
    cur = current_step(state, invoice["InvoiceId"])
    if not cur or cur["Step"] != "CTSO":
        raise ValueError(f"Invoice {invoice['InvoiceId']} is not waiting at the CTSO step.")
    confirm.verify_token(confirmation_token, "invoice", invoice["InvoiceId"], action, comment)

    cur.update({"Status": "Approved" if action == "approve" else "Change requested",
                "CompletedOn": today.isoformat(), "CompletedBy": actor, "Comment": comment})
    if action == "approve":
        nxt = next((w for w in work_items(state, invoice["InvoiceId"]) if w["Status"] == "Not started"), None)
        if nxt:
            nxt.update({"Status": "Pending", "AssignedOn": today.isoformat()})
            new_state = f"Pending {nxt['Step']}"
        else:
            invoice["Status"] = "Approved"
            new_state = "Approved - ready for invoice posting & payment"
    else:
        invoice["Status"] = "Change requested"
        new_state = "Returned to Technology Finance initiator (Request Change)"
    return {"invoiceId": invoice["InvoiceId"], "invoiceNumber": invoice["InvoiceNumber"], "action": action,
            "newWorkflowState": new_state}
