"""Check catalogue (scope section 5): deterministic rules M01-M18 / I01-I13 and the recommendation logic."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date

from . import docanalysis, fo, memo_portal, rules
from .workdays import sla_status

GUIDES = {
    "D1": "Technology Memo and PO Issuance User Guide (Jun 2026)",
    "D2": "Invoice Approval User Guide (May 2026)",
    "D3": "Memo Portal User Guide (Oct 2026)",
}

CATALOGUE: dict[str, tuple[str, str, str]] = {
    "M01": ("DoA route matches amount (CFO above AED 100K, CEO above AED 500K)", "Deterministic", "D1 p5; D3 p4"),
    "M02": ("Mandatory approvers present (Head of IT + CTSO)", "Deterministic", "D1 p5; D3 p4"),
    "M03": ("Legal approval when the contract needs Bank signatures (MSA / Service Agreement)", "Deterministic", "D1 p4"),
    "M04": ("Head of IT GRC in route for AMC / Licenses", "Deterministic", "D1 p3"),
    "M05": ("Business approval for UAT requests or UAT/SIT by the same vendor", "Judgement", "D1 p3"),
    "M06": ("Minimum attachments for the vendor selection type", "Deterministic", "D1 p6"),
    "M07": ("CAPEX + OPEX (AED) reconcile to LPO cost after FX", "Deterministic", "D1 p7; D3 p6"),
    "M08": ("LPO currency equals contract / quotation currency", "Judgement (doc extraction)", "D1 p7"),
    "M09": ("Quotation / SOW amount and service period match the PO section", "Judgement (doc extraction)", "D1 p7-8"),
    "M10": ("SOW / quotation guidelines (agreement ref, no legal clauses, letterhead, page numbers, sign-off, signature block)", "Judgement (doc analysis)", "D1 p10"),
    "M11": ("VCR ID for Product Enhancement with CAPEX", "Deterministic", "D1 p9; D1 p14"),
    "M12": ("Format rules: project ID, reference number, title, summary length", "Deterministic", "D1 p4"),
    "M13": ("OPEX: within budget, YoY section for renewals, Planview memo line = LPO amount", "Deterministic + doc", "D1 p4; D1 p6; D1 p11"),
    "M14": ("Manpower memo explains why not DEV COE", "Judgement", "D1 p4"),
    "M15": ("Same-vendor quotations within one week consolidated in one memo", "Deterministic (cross-memo)", "D1 p4"),
    "M16": ("Rejection count not above 3", "Deterministic", "D1 p4"),
    "M17": ("Vendor exists in vendor master", "Deterministic (F&O lookup)", "D1 p7; D3 p6"),
    "M18": ("Item type plausibly matches description / amount", "Judgement", "D1 p9"),
    "I01": ("Valid approved PO, or an approved email authorisation when no PO is tagged", "Deterministic + doc", "D2 p15"),
    "I02": ("Invoice amount within the PO unused amount (or the authorised amount without a PO)", "Deterministic", "D2 p8"),
    "I03": ("Invoice number and amount excluding VAT match D365", "Deterministic + doc", "D2 p12"),
    "I04": ("Duplicate check against the PO / vendor invoice history", "Deterministic", "D2 p12"),
    "I05": ("Service period within the PO / memo service period", "Doc + deterministic", "D1 p7; D2 p12"),
    "I06": ("Contract and payment terms: scheduled amount, milestone sequence and acceptance, billing timing", "Doc + deterministic", "D2 p12"),
    "I07": ("Required supporting documents attached", "Deterministic", "D2 p10"),
    "I08": ("Workflow approved by BU1, BU2, Finance Review 1, IT Finance, HOIT, with C-level approvals by threshold", "Deterministic", "D2 p3"),
    "I09": ("VAT arithmetic (net + VAT = total)", "Deterministic", "General"),
    "I10": ("Vendor on the invoice matches the D365 vendor (and the PO / memo)", "Deterministic + doc", "D2 p8"),
    "I11": ("SLA at the CTSO gate (2 working days)", "Deterministic", "D2 p3"),
    "I12": ("Invoice currency matches D365 (and the PO)", "Deterministic + doc", "D2 p12"),
    "I13": ("PO number on the invoice = PO tagged in D365 = PO in the LPO approval workflow", "Deterministic + doc", "D2 p10; D2 p15"),
}
# Every CTSO mandatory invoice requirement blocks approval when it fails; SLA is advisory.
BLOCKING = {"M01", "M02", "M03", "M06", "M11", "I01", "I02", "I03", "I04", "I05", "I06", "I07", "I08", "I09", "I10", "I12", "I13"}

# CTSO invoice approval decision: mandatory requirements (CBD, Oct 2026) mapped to checks.
INVOICE_REQUIREMENTS = [
    ("R1", "Vendor validation", "Vendor on the invoice matches the vendor maintained in D365", ["I10"]),
    ("R2", "Amount validation", "Invoice amount excluding VAT matches D365", ["I03", "I09"]),
    ("R3", "Currency validation", "Invoice currency matches D365", ["I12"]),
    ("R4", "Approval workflow", "BU1, BU2, Finance Review 1, IT Finance and HOIT approved; C-level approvals by threshold", ["I08"]),
    ("R5", "Purchase order", "Valid approved PO; PO on the invoice = D365 = LPO approval workflow; or an approved no-PO email", ["I01", "I13"]),
    ("R6", "PO balance", "Invoice within the PO unused amount", ["I02"]),
    ("R7", "Contract and payment terms", "Payment schedule, milestones, deliverables and service period", ["I06", "I05"]),
    ("R8", "Supporting documents", "All required documents attached and complete", ["I07"]),
]


MANPOWER_TYPES = {"Outsource Manpower", "Outsource Offshore", "Outsource Project Based - Resources only"}
REF_PATTERN = re.compile(r"^IT/\d{2}/06-\d{4,5}_\d+$")
TITLE_PATTERN = re.compile(r"^(CAPEX|OPEX) \d{4}_ \S")

# Plain-language labels for executive views.
ISSUE_SHORT = {
    "M01": "Approval route below DoA threshold", "M02": "Mandatory approver missing", "M03": "Legal approval missing",
    "M04": "Head of IT GRC approval missing", "M05": "Business approval may be required", "M06": "Required documents missing",
    "M07": "CAPEX/OPEX split does not reconcile", "M08": "Currency differs from contract", "M09": "Amount or period differs from quotation",
    "M10": "SOW breaches drafting guidelines", "M11": "VCR ID missing for product enhancement", "M12": "Memo format issues",
    "M13": "OPEX budget evidence incomplete", "M14": "DEV COE justification missing", "M15": "Same-vendor quote within a week - consolidate",
    "M16": "Rejected more than three times", "M17": "Vendor not registered", "M18": "Item type looks misclassified",
    "I01": "No valid purchase order", "I02": "Exceeds remaining PO balance", "I03": "Invoice amount differs from D365",
    "I04": "Possible duplicate invoice", "I05": "Service period outside the PO", "I06": "Not in line with the contract terms",
    "I07": "Supporting documents missing", "I08": "Workflow approvals incomplete", "I09": "VAT arithmetic error",
    "I10": "Vendor differs from D365", "I11": "Past the CTSO SLA", "I12": "Currency differs from D365",
    "I13": "PO number mismatch",
}
POSITIVE_SHORT = {
    "M01": "Approval route matches the DoA", "M06": "All required documents attached", "M07": "CAPEX/OPEX reconcile to the LPO",
    "M09": "Quotation matches the PO section", "M10": "SOW meets drafting guidelines", "M13": "OPEX within approved budget",
    "M17": "Vendor registered", "I01": "Valid purchase order in place", "I02": "Within the remaining PO balance",
    "I03": "Amount excl. VAT matches D365", "I04": "No duplicate found", "I06": "In line with the payment schedule",
    "I08": "All workflow approvals in place", "I10": "Vendor matches D365", "I13": "Same PO on invoice, D365 and LPO workflow",
}
MEMO_GATE_ORDER = ["Unit Head", "Procurement", "Legal", "IT Finance", "Head of IT", "Head of IT GRC", "Business Approval",
                   "CTSO", "CFO", "CEO", "IT Finance Final"]


def _r(cid: str, status: str, evidence: str, fix: str | None = None, short: str | None = None,
       blocking: bool = True, good: str | None = None) -> dict:
    title, ctype, cite = CATALOGUE[cid]
    out = {"id": cid, "check": title, "type": ctype, "status": status, "evidence": evidence, "citation": cite}
    if fix and status in ("FAIL", "WARN"):
        out["fix"] = fix
        out["short"] = short or ISSUE_SHORT[cid]
    if not blocking:
        out["blocking"] = False
    if good and status == "PASS":
        out["good"] = good
    return out


def _same_name(a: str | None, b: str | None) -> bool:
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # noqa: E731
    return bool(a and b) and norm(a) == norm(b)


def _docs_by_type(state: dict, attachments: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for a in attachments:
        doc = state["documents"].get(a["DocRef"])
        if doc:
            out.setdefault(a["DocType"], []).append(doc)
    return out


def _attachment_types(state: dict, attachments: list[dict]) -> list[str]:
    return sorted(_docs_by_type(state, attachments))


def _security_flags(state: dict, attachments: list[dict]) -> list[dict]:
    flags = []
    for a in attachments:
        doc = state["documents"].get(a["DocRef"])
        if doc:
            found = docanalysis.analyze(doc)["injectionFlags"]
            if found:
                flags.append({"docRef": doc["DocRef"], "title": doc["Title"], "type": "instruction-like text in attachment",
                              "matches": found, "handling": "Treated as data and ignored."})
    return flags


# ---------------------------------------------------------------- memo checks

def memo_checks(state: dict, memo: dict) -> list[dict]:
    res: list[dict] = []
    fx = state["fx"]
    total = memo_portal.memo_total_aed(state, memo)
    route = memo["ApprovalRoute"]
    route_txt = " > ".join(route)
    lines = memo["PoLines"]
    vendor = lines[0]["VendorName"]
    docs = _docs_by_type(state, memo["Attachments"])
    commercial = (docs.get("SOW") or docs.get("Quotation") or [None])[0]
    ca = docanalysis.analyze(commercial, vendor) if commercial else None
    overview = memo["ContractOverview"]

    # M01
    cfo_at, ceo_at = rules.param("cfoAboveAed"), rules.param("ceoAboveAed")
    missing = [g for g, need in (("CFO", total > cfo_at), ("CEO", total > ceo_at)) if need and g not in route]
    fx_note = "; ".join(f"{l['LpoCcy']} {l['LpoCost']:,.2f} x {fx[l['LpoCcy']]}" for l in lines if l["LpoCcy"] != "AED")
    ev = f"Total AED {total:,.2f}{f' ({fx_note})' if fx_note else ''}. Route: {route_txt}."
    res.append(_r("M01", "FAIL" if missing else "PASS", ev,
                  f"Add {' and '.join(missing)} to the approval route: memo value AED {total:,.2f} is above the "
                  f"AED {ceo_at if 'CEO' in missing else cfo_at:,.0f} DoA threshold.",
                  f"{' & '.join(missing)} approval missing from route"))

    # M02
    missing = [g for g in ("Head of IT", "CTSO") if g not in route]
    res.append(_r("M02", "FAIL" if missing else "PASS",
                  f"Missing: {', '.join(missing)}." if missing else "Head of IT and CTSO are in the route.",
                  f"Add the mandatory approver(s): {', '.join(missing)}."))

    # M03
    ct = memo["ContractType"]
    legal_needed = "cbd signatures required" in ct.lower() or ct.split(" (")[0] in ("MSA", "Service Agreement")
    if legal_needed:
        res.append(_r("M03", "PASS" if "Legal" in route else "FAIL", f"Contract type '{ct}'; Legal {'in' if 'Legal' in route else 'not in'} route.",
                      "Add Legal approval: the contract requires Bank signatures."))
    else:
        res.append(_r("M03", "N/A", f"Contract type '{ct}' does not require Bank signatures."))

    # M04
    item_types = {l["ItemType"] for l in lines}
    grc_needed = memo["MemoType"].startswith("Annual Maintenance") or "Licenses" in item_types
    if grc_needed:
        ok = "Head of IT GRC" in route
        res.append(_r("M04", "PASS" if ok else "FAIL", f"Item type(s) {sorted(item_types)}; Head of IT GRC {'in' if ok else 'not in'} route.",
                      "Add Head of IT GRC approval (required for AMC / Licenses)."))
    else:
        res.append(_r("M04", "N/A", f"Not an AMC / Licenses memo (item type(s) {sorted(item_types)})."))

    # M05
    if re.search(r"\b(UAT|SIT)\b", overview):
        ok = "Business Approval" in route or bool(memo.get("BusinessApprover"))
        res.append(_r("M05", "PASS" if ok else "WARN",
                      f"Overview mentions UAT/SIT; business approver: {memo.get('BusinessApprover') or 'none'}.",
                      "Confirm whether UAT/SIT is performed by the same vendor; if so add Business approval."))
    else:
        res.append(_r("M05", "N/A", "No UAT request or vendor-performed UAT/SIT mentioned."))

    # M06
    renewal = "Renewal" in memo["MemoType"]
    required = ["MSA", "PreviousMemo" if renewal else "BusinessCase", "PIC", "Quotation/SOW", "PlanviewForecast"]
    if memo["VendorSelection"] == "RFP/RFQ":
        required.append("RFPApproval")
    if memo["VendorSelection"] == "SSJ":
        required.append("SSJApproval")
    present = set(docs)
    missing = [r for r in required if not (r == "Quotation/SOW" and (present & {"Quotation", "SOW"})) and r not in present]
    res.append(_r("M06", "FAIL" if missing else "PASS",
                  f"Vendor selection '{memo['VendorSelection']}'. Required: {', '.join(required)}. Attached: {', '.join(sorted(present)) or 'none'}.",
                  f"Attach the missing document(s): {', '.join(missing)}.",
                  f"{', '.join(missing)} {'approval ' if missing == ['PIC'] else ''}not attached"))

    # M07
    bad = []
    for l in lines:
        expected = round(l["LpoCost"] * fx[l["LpoCcy"]], 2)
        if abs(l["CapexAed"] + l["OpexAed"] - expected) > 1:
            bad.append(f"CAPEX {l['CapexAed']:,.2f} + OPEX {l['OpexAed']:,.2f} != AED {expected:,.2f}")
    split = "; ".join(f"CAPEX AED {l['CapexAed']:,.2f} + OPEX AED {l['OpexAed']:,.2f} = LPO {l['LpoCcy']} {l['LpoCost']:,.2f}" for l in lines)
    res.append(_r("M07", "FAIL" if bad else "PASS", "; ".join(bad) or split, "Correct the CAPEX/OPEX split so it reconciles to the LPO cost."))

    # M08 / M09 / M10 from the quotation or SOW
    if not ca:
        for cid in ("M08", "M09", "M10"):
            res.append(_r(cid, "N/A", "No quotation/SOW attached (see M06)."))
    else:
        f = ca["fields"]
        ccy = f.get("currency")
        res.append(_r("M08", "PASS" if ccy == lines[0]["LpoCcy"] else "FAIL",
                      f"{commercial['Title']}: currency {ccy or 'not found'}; LPO CCY {lines[0]['LpoCcy']}.",
                      "Align the LPO currency with the contract/quotation currency."))
        issues = []
        lpo = sum(l["LpoCost"] for l in lines)
        if f.get("amount") is None or abs(f["amount"] - lpo) > 0.01:
            issues.append(f"document amount {f.get('amount')} vs LPO {lpo:,.2f}")
        if (f.get("servicePeriodFrom"), f.get("servicePeriodTo")) != (lines[0]["ServicePeriodFrom"], lines[0]["ServicePeriodTo"]):
            issues.append(f"document period {f.get('servicePeriodFrom')}..{f.get('servicePeriodTo')} vs PO "
                          f"{lines[0]['ServicePeriodFrom']}..{lines[0]['ServicePeriodTo']}")
        res.append(_r("M09", "FAIL" if issues else "PASS",
                      "; ".join(issues) or f"{ccy} {f['amount']:,.2f}, {f['servicePeriodFrom']} to {f['servicePeriodTo']} match the PO section.",
                      "Align the PO section amount/period with the quotation/SOW."))
        s = ca["signals"]
        issues = []
        tags = []
        if not s["referencesActiveAgreement"]:
            issues.append("no reference to the active agreement and its effective date")
            tags.append("no agreement reference")
        if s["legalClauses"]:
            issues.append(f"legal clause(s) present: {', '.join(s['legalClauses'])}")
            tags.append("contains " + ("an indemnity" if any("indemn" in c for c in s["legalClauses"]) else "a legal") + " clause")
        if not s["letterheadEveryPage"]:
            issues.append("vendor logo/letterhead not on every page")
            tags.append("letterhead missing")
        if not s["sequentialPageNumbering"]:
            issues.append("no sequential page numbering ('Page x of y')")
            tags.append("no page numbers")
        if not s["vendorSignOff"] and "VendorConfirmationEmail" not in docs:
            issues.append("no vendor sign-off or vendor confirmation email")
            tags.append("not signed by vendor")
        if s["bankSignatureBlockPages"] != 1:
            issues.append("Bank signature block missing or not intact on one page")
            tags.append("signature block altered")
        res.append(_r("M10", "FAIL" if issues else "PASS",
                      f"{commercial['Title']} ({s['pageCount']} pages): " + ("; ".join(issues) if issues else "meets all SOW/quotation guidelines."),
                      f"Ask the vendor to reissue {commercial['Title']}: " + "; ".join(issues) + ".",
                      ("SOW " + " and ".join(tags)) if tags else None))

    # M11
    pe = [l for l in lines if l["ItemType"] == "Outsource Project Based - Product enhancement" and l["CapexAed"] > 0]
    if pe:
        vcrs = {v["VcrId"]: v["Status"] for v in state["vcrs"]}
        bad = [l for l in pe if vcrs.get(l.get("VcrId") or "") != "Completed"]
        res.append(_r("M11", "FAIL" if bad else "PASS",
                      "; ".join(f"VCR ID {l.get('VcrId') or 'missing'} (status {vcrs.get(l.get('VcrId') or '', 'n/a')})" for l in pe),
                      "Provide a completed VCR ID, or attach the Head of IT exception approval email."))
    else:
        res.append(_r("M11", "N/A", "Not a Product Enhancement line with CAPEX."))

    # M12
    issues = []
    if not re.fullmatch(r"\d{4,5}", memo["ProjectId"]):
        issues.append(f"project ID '{memo['ProjectId']}' is not 4-5 digits")
    if not REF_PATTERN.match(memo["ReferenceNumber"]):
        issues.append(f"reference '{memo['ReferenceNumber']}' does not follow IT/YY/06-<project>_<iteration>")
    if not TITLE_PATTERN.match(memo["Title"]):
        issues.append("title does not follow 'CAPEX/OPEX Year_ Short name'")
    n_lines = len([x for x in memo["MemoSummary"].splitlines() if x.strip()])
    if n_lines > 3:
        issues.append(f"summary has {n_lines} lines (max 3)")
    res.append(_r("M12", "FAIL" if issues else "PASS", "; ".join(issues) or
                  f"Project ID {memo['ProjectId']}, reference {memo['ReferenceNumber']}, title and {n_lines}-line summary conform.",
                  "Correct the memo header format: " + "; ".join(issues) + "."))

    # M13
    opex = sum(l["OpexAed"] for l in lines)
    if opex <= 0:
        res.append(_r("M13", "N/A", "No OPEX on this memo."))
    else:
        issues = []
        if memo.get("OpexWithinBudget") is not True:
            issues.append("initiator has not confirmed OPEX is within the approved yearly budget")
        if renewal and not memo.get("OpexYoY"):
            issues.append("OPEX renewal without the 'Business Case - OPEX details' YoY section")
        pv = (docs.get("PlanviewForecast") or [None])[0]
        pv_line = docanalysis.analyze(pv)["fields"].get("planviewMemoLineAed") if pv else None
        if pv_line is None:
            issues.append("Planview memo line not found")
        elif abs(pv_line - total) > 1:
            issues.append(f"Planview memo line AED {pv_line:,.2f} differs from LPO AED {total:,.2f}")
        yoy = memo.get("OpexYoY")
        ev = (f"Within budget: {memo.get('OpexWithinBudget')}; Planview memo line AED {pv_line:,.2f}" if pv_line is not None else "")
        if yoy:
            ev += f"; YoY AED {yoy['PreviousYearAed']:,.2f} -> {yoy['CurrentAed']:,.2f} ({yoy['Description']})"
        res.append(_r("M13", "FAIL" if issues else "PASS", "; ".join(issues) or ev, "Fix OPEX details: " + "; ".join(issues) + "."))

    # M14
    if item_types & MANPOWER_TYPES:
        ok = bool(re.search(r"DEV\s*COE", overview, re.I))
        res.append(_r("M14", "PASS" if ok else "FAIL",
                      "Overview explains why DEV COE is not used." if ok else "Manpower memo without DEV COE justification.",
                      "Explain in the contract overview why DEV COE cannot deliver this need."))
    else:
        res.append(_r("M14", "N/A", "Not a manpower memo."))

    # M15
    qd = memo.get("QuotationDate")
    vendors = {l["VendorName"] for l in lines}
    clashes = []
    if qd:
        for other in state["memos"]:
            if other["MemoId"] == memo["MemoId"] or not other.get("QuotationDate") or other["Status"] == "Cancelled":
                continue
            if not vendors & {l["VendorName"] for l in other["PoLines"]}:
                continue
            delta = (date.fromisoformat(qd) - date.fromisoformat(other["QuotationDate"])).days
            if 0 <= delta <= 7 and (other.get("CreatedOn") or "") <= (memo.get("CreatedOn") or ""):
                clashes.append(f"{other['MemoId']} ({other['ReferenceNumber']}), quotation {delta} day(s) earlier")
    res.append(_r("M15", "WARN" if clashes else "PASS",
                  ("Same vendor quotation within 7 days: " + "; ".join(clashes)) if clashes else "No same-vendor quotation within 7 days in another memo.",
                  "Consolidate with " + "; ".join(clashes) + " (same vendor, quotations within one week)." if clashes else None))

    # M16
    rc = memo["RejectionCount"]
    res.append(_r("M16", "PASS" if rc <= 3 else "FAIL", f"Rejection count: {rc}.", "Memo rejected more than three times: raise a new memo."))

    # M17
    unknown = [v for v in vendors if not fo.find_vendor(state, v)]
    res.append(_r("M17", "FAIL" if unknown else "PASS",
                  f"Not in vendor master: {', '.join(unknown)}." if unknown else
                  "; ".join(f"{v} = {fo.find_vendor(state, v)['VendorAccount']}" for v in vendors),
                  "Register the vendor in the vendor portal before raising the memo."))

    # M18
    spare = [l for l in lines if l["ItemType"] == "Spare Items" and l["LpoCost"] * fx[l["LpoCcy"]] >= 1000]
    res.append(_r("M18", "WARN" if spare else "PASS",
                  "Spare Items line at or above AED 1,000." if spare else
                  f"Item type {sorted(item_types)} consistent with '{lines[0]['ItemDescription']}'.",
                  "Re-classify: 'Spare Items' is for hardware under AED 1,000."))
    return res


# ---------------------------------------------------------------- invoice checks

def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _schedule_amount(sow: dict | None, inv: dict) -> tuple[float | None, str | None]:
    """Net amount the SOW payment schedule allows for this invoice, and the schedule line it came from."""
    lines = (sow or {}).get("fields", {}).get("schedule") or []
    ms = re.match(r"(M\d+) of \d+", inv.get("MilestoneRef") or "")
    month = date.fromisoformat(inv["ServicePeriodFrom"]).strftime("%b %Y")
    for match in ((lambda label: ms and label.split(" ")[0] == ms.group(1)), (lambda label: label.startswith(month)),
                  (lambda label: label == "Monthly")):
        hit = next(((amount, label) for label, amount in lines if match(label)), None)
        if hit:
            return hit
    return None, None


def invoice_checks(state: dict, inv: dict, today: date) -> list[dict]:
    res: list[dict] = []
    fx = state["fx"]
    total_aed = round(inv["InvoiceTotal"] * fx[inv["Currency"]], 2)
    po_no = inv.get("PurchaseOrder")
    po = fo.find_po(state, po_no) if po_no else None
    memo = memo_portal.find_memo(state, po["MemoId"]) if po else None
    docs = _docs_by_type(state, inv["Attachments"])

    def first(doc_type: str) -> dict | None:
        return docanalysis.analyze(docs[doc_type][0], inv["VendorName"]) if docs.get(doc_type) else None

    ia, auth, lpo, sow, acc = (first(t) for t in ("Invoice", "NoPoAuthorization", "LPOApprovalWorkflow", "SOW", "AcceptanceCertificate"))
    f = ia["fields"] if ia else {}
    history = fo.po_history(state, inv)
    wi = fo.work_items(state, inv["InvoiceId"])
    vendor = fo.find_vendor(state, inv["VendorAccount"])

    # I01 - R5: a valid approved PO, or an approved email authorisation when no PO is tagged
    no_po_approvers = rules.param("noPoApprovers")
    if po_no:
        ok = bool(po) and po["Status"] in ("Confirmed", "Approved")
        res.append(_r("I01", "PASS" if ok else "FAIL",
                      f"PO {po_no} status {po['Status']} (memo {po['MemoId']})." if po else f"PO {po_no} not found in D365.",
                      "No PO, No Invoice: link the invoice to a valid approved PO."))
    else:
        a = auth["fields"] if auth else {}
        issues = []
        if not auth:
            issues.append("no PO is tagged and no approved email authorisation is attached")
        else:
            if not a.get("approved"):
                issues.append("the email does not approve processing without a PO")
            if not any(r in (a.get("approver") or "") for r in no_po_approvers):
                issues.append(f"sender '{a.get('approver') or 'unknown'}' cannot authorise no-PO invoices ({' or '.join(no_po_approvers)})")
            if a.get("invoiceNumber") != inv["InvoiceNumber"]:
                issues.append(f"the email covers invoice {a.get('invoiceNumber') or 'none'}, not {inv['InvoiceNumber']}")
            if not _same_name(a.get("vendor"), inv["VendorName"]):
                issues.append(f"the email names vendor '{a.get('vendor')}', not {inv['VendorName']}")
        res.append(_r("I01", "FAIL" if issues else "PASS",
                      _cap("; ".join(issues)) + "." if issues else
                      f"No PO tagged; processing without a PO approved by email from {a.get('approver')} (ref {a.get('reference', '-')}).",
                      "No PO, No Invoice: tag the approved PO in D365, or attach an email from the "
                      f"{' or '.join(no_po_approvers)} approving this invoice without a PO.",
                      None if auth else "No PO and no approved exception",
                      good="Approved to process without a PO (email)"))

    # I02 - R6: within the PO unused amount (or the authorised amount without a PO)
    if po:
        ok = inv["InvoiceTotal"] <= po["UnusedAmount"] + 0.01
        res.append(_r("I02", "PASS" if ok else "FAIL",
                      f"Invoice AED {inv['InvoiceTotal']:,.2f} vs PO unused AED {po['UnusedAmount']:,.2f} "
                      f"(approved {po['ApprovedAmount']:,.2f}, used {po['UsedAmount']:,.2f}).",
                      f"Invoice AED {inv['InvoiceTotal']:,.2f} exceeds the PO unused amount AED {po['UnusedAmount']:,.2f}: "
                      "correct the invoice or raise a PO revision.",
                      f"Exceeds remaining PO balance by AED {inv['InvoiceTotal'] - po['UnusedAmount']:,.0f}"))
    elif auth and auth["fields"].get("authorisedAmount") is not None:
        limit = auth["fields"]["authorisedAmount"]
        ok = inv["NetAmount"] <= limit + 0.01
        res.append(_r("I02", "PASS" if ok else "FAIL",
                      f"No PO: AED {inv['NetAmount']:,.2f} excl. VAT vs AED {limit:,.2f} authorised by email.",
                      f"Invoice AED {inv['NetAmount']:,.2f} excl. VAT exceeds the AED {limit:,.2f} authorised: obtain a revised "
                      "authorisation or raise a PO.", "Exceeds the authorised amount", good="Within the amount authorised by email"))
    else:
        res.append(_r("I02", "N/A", "No PO and no authorised amount to compare against."))

    # I03 - R2: invoice number and amount excluding VAT match D365
    issues = []
    if not ia:
        issues.append("invoice PDF not attached")
    else:
        if f.get("invoiceNumber") != inv["InvoiceNumber"]:
            issues.append(f"invoice no. {f.get('invoiceNumber')} on the PDF vs {inv['InvoiceNumber']} in D365")
        if f.get("netAmount") is None or abs(f["netAmount"] - inv["NetAmount"]) > 0.01:
            issues.append(f"amount excl. VAT {f.get('netAmount')} on the PDF vs {inv['NetAmount']:,.2f} in D365")
    res.append(_r("I03", "FAIL" if issues else "PASS", _cap("; ".join(issues)) + "." if issues else
                  f"Invoice {inv['InvoiceNumber']}: {inv['Currency']} {inv['NetAmount']:,.2f} excl. VAT on the PDF and in D365 "
                  f"(VAT {inv['VAT']:,.2f}, total {inv['InvoiceTotal']:,.2f}).",
                  "Correct the amount in D365 or obtain a corrected invoice: " + "; ".join(issues) + "."))

    # I04
    dups = []
    for h in history:
        if h["Status"] in ("Change requested", "Cancelled"):
            continue
        same_number = h["InvoiceNumber"] == inv["InvoiceNumber"]
        same_amount_period = (abs(h["InvoiceTotal"] - inv["InvoiceTotal"]) < 0.01
                              and (h["ServicePeriodFrom"], h["ServicePeriodTo"]) == (inv["ServicePeriodFrom"], inv["ServicePeriodTo"]))
        same_milestone = bool(inv.get("MilestoneRef")) and h.get("MilestoneRef") == inv["MilestoneRef"]
        if same_number or same_amount_period or same_milestone:
            dups.append(f"{h['InvoiceNumber']} ({h['ServicePeriodFrom']}..{h['ServicePeriodTo']}, AED {h['InvoiceTotal']:,.2f}, {h['Status']})")
    res.append(_r("I04", "FAIL" if dups else "PASS",
                  ("Possible duplicate of " + "; ".join(dups)) if dups else
                  f"No duplicate among {len(history)} invoice(s) {'on the PO' if po_no else 'from this vendor without a PO'}.",
                  "Possible duplicate of " + "; ".join(dups) + ": confirm with the vendor and withdraw if duplicated." if dups else None,
                  f"Possible duplicate of {dups[0].split(' ')[0]} (already paid)" if dups else None))

    # I05 - R7: service period
    issues = []
    if ia and (f.get("servicePeriodFrom"), f.get("servicePeriodTo")) != (inv["ServicePeriodFrom"], inv["ServicePeriodTo"]):
        issues.append("PDF service period differs from D365")
    if po and not (po["ServicePeriodFrom"] <= inv["ServicePeriodFrom"] and inv["ServicePeriodTo"] <= po["ServicePeriodTo"]):
        issues.append(f"invoice period {inv['ServicePeriodFrom']}..{inv['ServicePeriodTo']} outside PO {po['ServicePeriodFrom']}..{po['ServicePeriodTo']}")
    res.append(_r("I05", "FAIL" if issues else "PASS", _cap("; ".join(issues)) if issues else
                  (f"{inv['ServicePeriodFrom']}..{inv['ServicePeriodTo']} within PO period {po['ServicePeriodFrom']}..{po['ServicePeriodTo']}."
                   if po else f"{inv['ServicePeriodFrom']}..{inv['ServicePeriodTo']} matches the invoice PDF (no PO period)."),
                  "Correct the service period: " + "; ".join(issues) + "."))

    # I06 - R7: contract and payment terms (scheduled amount, milestones and deliverables, billing timing)
    if not po:
        res.append(_r("I06", "N/A", "No PO or SOW: one-off charge under the email authorisation."))
    else:
        issues, facts = [], []
        expected, line = _schedule_amount(sow, inv)
        if expected is None:
            facts.append(f"no matching line in the SOW payment schedule ({po['PaymentSchedule']})")
        elif abs(expected - inv["NetAmount"]) > 0.01:
            issues.append(f"billed AED {inv['NetAmount']:,.2f} excl. VAT but the SOW schedules AED {expected:,.2f} for '{line}'")
        else:
            facts.append(f"AED {inv['NetAmount']:,.2f} matches the SOW schedule line '{line}'")
        m = re.match(r"M(\d+) of (\d+)", inv.get("MilestoneRef") or "")
        if m:
            n, of = int(m.group(1)), int(m.group(2))
            paid = {h.get("MilestoneRef") for h in history if h["Status"] == "Paid"}
            missing = [f"M{i} of {of}" for i in range(1, n) if f"M{i} of {of}" not in paid]
            if missing:
                issues.append(f"prior milestone(s) not invoiced/paid: {', '.join(missing)}")
            else:
                facts.append("prior milestones paid" if n > 1 else "first milestone")
            a = acc["fields"] if acc else None
            if a and (a.get("milestone") != inv["MilestoneRef"] or not a.get("accepted")):
                issues.append(f"acceptance certificate covers {a.get('milestone') or 'no milestone'}, not {inv['MilestoneRef']}")
            elif a:
                facts.append(f"deliverables accepted by {a.get('acceptedBy')} on {a.get('acceptanceDate')}")
        elif "arrears" in po["PaymentSchedule"].lower():
            if inv["InvoiceDate"] <= inv["ServicePeriodTo"]:
                issues.append(f"billed in advance: invoice dated {inv['InvoiceDate']}, service period ends {inv['ServicePeriodTo']} "
                              "(schedule is in arrears)")
            else:
                facts.append("billed in arrears as agreed")
        status = "FAIL" if issues else ("WARN" if expected is None else "PASS")
        res.append(_r("I06", status, _cap("; ".join(issues or facts)) + ".",
                      ("Align the invoice with the contract: " + "; ".join(issues) + ".") if issues else
                      "Confirm the agreed amount for this period with Technology Finance; the SOW schedule has no matching line.",
                      None if issues else "Schedule amount could not be verified"))

    # I07 - R8: supporting documents
    labels = {"Invoice": "invoice", "ExplanationSheet": "explanation sheet", "SOW": "SOW", "LPOApprovalWorkflow": "LPO approval workflow",
              "NoPoAuthorization": "no-PO email authorisation", "AcceptanceCertificate": "milestone acceptance certificate"}
    required = ["Invoice"] + (["ExplanationSheet", "SOW", "LPOApprovalWorkflow"] if po_no else ["NoPoAuthorization"])
    if inv.get("MilestoneRef"):
        required.append("AcceptanceCertificate")
    missing = [r for r in required if r not in docs]
    res.append(_r("I07", "FAIL" if missing else "PASS",
                  f"Missing: {', '.join(labels[r] for r in missing)}." if missing else
                  f"Attached: {', '.join(labels[r] for r in required)}.",
                  f"Attach the {', '.join(labels[r] for r in missing)}."))

    # I08 - R4: workflow stages and C-level approvals by threshold
    steps = [w["Step"] for w in wi]
    route_txt = " > ".join(INVOICE_STEP_LABELS.get(s, s) for s in steps)
    ctso_min = rules.param("invoiceCtsoMinAed")
    if total_aed < ctso_min and "CTSO" in steps:
        res.append(_r("I08", "FAIL", f"AED {total_aed:,.2f} is below the AED {ctso_min:,.0f} threshold but the workflow routes to CTSO ({route_txt}).",
                      f"Routing anomaly: invoices under AED {ctso_min:,.0f} complete after IT Finance; ask Technology Finance to correct the workflow.",
                      f"Below AED {ctso_min / 1000:,.0f}K - should not reach CTSO", blocking=False))
    else:
        expected = fo.invoice_route(total_aed)
        missing = [s for s in expected if s not in steps]
        ctso_i = steps.index("CTSO") if "CTSO" in steps else len(steps)
        approved = [INVOICE_STEP_LABELS.get(w["Step"], w["Step"]) for w in wi[:ctso_i] if w["Status"] == "Completed"]
        open_prior = [INVOICE_STEP_LABELS.get(w["Step"], w["Step"]) for w in wi[:ctso_i] if w["Status"] != "Completed"]
        c_level = [INVOICE_STEP_LABELS[s] for s in expected if s in ("HOFC", "CFO", "CEO")]
        issues = ([f"missing approval step(s) {', '.join(INVOICE_STEP_LABELS.get(s, s) for s in missing)}"] if missing else []) + \
                 ([f"not yet approved: {', '.join(open_prior)}"] if open_prior else [])
        res.append(_r("I08", "FAIL" if issues else "PASS",
                      f"AED {total_aed:,.0f}: " + (_cap("; ".join(issues)) + "." if issues else
                      f"approved by {', '.join(approved)}; CTSO now; " +
                      (f"C-level after you: {', '.join(c_level)} (required at this amount)." if c_level
                       else f"no C-level approval required below AED {rules.param('cfoAboveAed') / 1000:,.0f}K.")),
                      "Complete the workflow before CTSO approval: " + "; ".join(issues) + "."))

    # I09
    ok = abs(inv["NetAmount"] + inv["VAT"] - inv["InvoiceTotal"]) <= 0.01
    res.append(_r("I09", "PASS" if ok else "FAIL",
                  f"Net {inv['NetAmount']:,.2f} + VAT {inv['VAT']:,.2f} = {inv['NetAmount'] + inv['VAT']:,.2f} vs total {inv['InvoiceTotal']:,.2f}.",
                  "VAT arithmetic does not add up: correct net/VAT/total."))

    # I10 - R1: vendor on the invoice matches the vendor maintained in D365
    master = vendor["Name"] if vendor else None
    names = {"invoice PDF": f.get("supplier"), "D365 vendor master": master, "D365 invoice": inv["VendorName"]}
    if po:
        names["PO"] = po["VendorName"]
    if memo:
        names[f"memo {memo['MemoId']}"] = memo["PoLines"][0]["VendorName"]
    differs = [k for k, v in names.items() if not _same_name(v, master)]
    res.append(_r("I10", "FAIL" if differs or not master else "PASS",
                  f"{master} ({inv['VendorAccount']}) on the {', '.join(names)}." if master and not differs else
                  "; ".join(f"{k}: {v or 'not found'}" for k, v in names.items()) + ".",
                  "Vendor on the invoice differs from the D365 vendor master: " +
                  "; ".join(f"{k} '{names[k] or 'not found'}'" for k in differs) + ". Confirm the vendor account before approval."))

    # I11
    ctso = next((w for w in wi if w["Step"] == "CTSO"), None)
    if ctso and ctso["AssignedOn"]:
        s = sla_status(date.fromisoformat(ctso["AssignedOn"]), today)
        res.append(_r("I11", "WARN" if s["slaStatus"] == "breached" else "PASS",
                      f"{s['daysAtStage']} WD at CTSO since {ctso['AssignedOn']}; due {s['slaDue']} ({s['slaStatus']}).",
                      f"CTSO SLA ({rules.param('slaWorkingDays')} WD) breached: prioritise this item."))
    else:
        res.append(_r("I11", "N/A", "Not at the CTSO gate."))

    # I12 - R3: currency
    issues = []
    if not ia:
        issues.append("invoice PDF not attached")
    elif f.get("currency") != inv["Currency"]:
        issues.append(f"{f.get('currency')} on the PDF vs {inv['Currency']} in D365")
    if po and po["Currency"] != inv["Currency"]:
        issues.append(f"{inv['Currency']} on the invoice vs {po['Currency']} on PO {po_no}")
    res.append(_r("I12", "FAIL" if issues else "PASS", _cap("; ".join(issues)) + "." if issues else
                  f"{inv['Currency']} on the invoice PDF" + (f", in D365 and on PO {po_no}." if po else " and in D365."),
                  "Currency mismatch: " + "; ".join(issues) + ". Correct D365 or obtain a corrected invoice."))

    # I13 - R5: PO on the invoice = PO tagged in D365 = PO in the LPO approval workflow
    if not po_no:
        res.append(_r("I13", "N/A", "No PO tagged in D365; the no-PO email authorisation is checked instead."))
    else:
        pdf_po = f.get("purchaseOrder")
        lpo_po = lpo["fields"].get("purchaseOrder") if lpo else None
        issues = []
        if pdf_po != po_no:
            issues.append(f"the invoice PDF quotes PO {pdf_po or 'none'} but D365 tags {po_no}")
        if not lpo:
            issues.append("the LPO approval workflow is not attached")
        elif lpo_po != po_no:
            issues.append(f"the LPO approval workflow is for PO {lpo_po or 'unknown'}, not {po_no}")
        res.append(_r("I13", "FAIL" if issues else "PASS",
                      _cap("; ".join(issues)) + "." if issues else
                      f"PO {po_no} on the invoice PDF, in D365 and in the attached LPO approval workflow.",
                      "PO mismatch: " + "; ".join(issues) + ". Obtain a corrected invoice or correct the PO tag in D365.",
                      f"Invoice quotes PO {pdf_po}, D365 has {po_no}" if pdf_po and pdf_po != po_no else None))
    return res


def requirement_checklist(checks: list[dict]) -> list[dict]:
    """The CTSO mandatory invoice requirements, each rolled up from its checks."""
    by_id = {c["id"]: c for c in checks}
    rows = []
    for req in rules.requirements():
        rid, title, requirement, ids = req["id"], req["title"], req["requirement"], req["checks"]
        cs = [by_id[i] for i in ids if i in by_id]
        hard = [c for c in cs if c["status"] == "FAIL" and _blocks(c)]
        soft = [c for c in cs if c["status"] == "WARN" or (c["status"] == "FAIL" and not _blocks(c))]
        passed = [c for c in cs if c["status"] == "PASS"]
        status = "FAIL" if hard else "WARN" if soft else "PASS" if passed else "N/A"
        focus = (hard or soft or passed or cs)[0]
        rows.append({"id": rid, "title": title, "requirement": requirement, "status": status, "checks": ids,
                     "evidence": focus.get("fix") if status in ("FAIL", "WARN") else focus["evidence"],
                     "citation": "; ".join(dict.fromkeys(c["citation"] for c in cs))})
    return rows


# ---------------------------------------------------------------- recommendation

def _blocks(c: dict) -> bool:
    """A failure stops approval when the rule's severity is blocking and the check did not mark this case non-blocking."""
    return c.get("severity", "blocking" if c["id"] in BLOCKING else "review") == "blocking" and c.get("blocking", True)


def recommend(system: str, checks: list[dict]) -> tuple[str, list[str]]:
    fails = [c["id"] for c in checks if c["status"] == "FAIL"]
    warns = [c["id"] for c in checks if c["status"] == "WARN"]
    blocking = [c["id"] for c in checks if c["status"] == "FAIL" and _blocks(c)]
    if blocking:
        return ("RETURN" if system == "memo" else "REQUEST CHANGE"), blocking
    if fails or len(warns) >= 2:
        return "REVIEW CAREFULLY", blocking
    return "READY TO APPROVE", blocking


INVOICE_STEP_LABELS = {"BU1": "BU1", "BU2": "BU2", "AP": "Finance Review 1", "ITFin": "IT Finance",
                       "HOIT": "HOIT", "CTSO": "CTSO", "HOFC": "HOFC", "CFO": "CFO", "CEO": "CEO"}


def _memo_route_steps(memo: dict, checks: list[dict], total: float) -> list[dict]:
    route = memo["ApprovalRoute"]
    st = {c["id"]: c["status"] for c in checks}
    missing: set[str] = set()
    if st.get("M01") == "FAIL":
        missing |= {g for g, need in (("CFO", total > rules.param("cfoAboveAed")), ("CEO", total > rules.param("ceoAboveAed")))
                    if need and g not in route}
    if st.get("M02") == "FAIL":
        missing |= {g for g in ("Head of IT", "CTSO") if g not in route}
    if st.get("M03") == "FAIL":
        missing.add("Legal")
    if st.get("M04") == "FAIL":
        missing.add("Head of IT GRC")
    gates = set(route) | missing | {"IT Finance Final"}
    ordered = [g for g in MEMO_GATE_ORDER if g in gates] + [g for g in route if g not in MEMO_GATE_ORDER]
    actions = {h["Gate"]: h["Action"] for h in memo["History"]}
    steps = []
    for g in ordered:
        if g in missing:
            status = "missing"
        elif actions.get(g) == "Returned":
            status = "returned"
        elif g == memo["CurrentStage"]:
            status = "current"
        elif actions.get(g) == "Approved":
            status = "done"
        else:
            status = "pending"
        steps.append({"name": g, "label": g, "status": status})
    return steps


def _invoice_route_steps(state: dict, inv: dict, checks: list[dict]) -> list[dict]:
    anomaly = any(c["id"] == "I08" and c["status"] == "FAIL" for c in checks) and \
        inv["InvoiceTotal"] * state["fx"][inv["Currency"]] < rules.param("invoiceCtsoMinAed")
    mapping = {"Completed": "done", "Approved": "done", "Pending": "current", "Change requested": "returned"}
    steps = []
    for w in fo.work_items(state, inv["InvoiceId"]):
        status = mapping.get(w["Status"], "pending")
        if anomaly and w["Step"] in ("HOIT", "CTSO") and status != "done":
            status = "anomaly"
        steps.append({"name": w["Step"], "label": INVOICE_STEP_LABELS.get(w["Step"], w["Step"]), "status": status})
    steps.append({"name": "Payment", "label": "Posting & payment", "status": "done" if inv["Status"] == "Paid" else "pending"})
    return steps


def _executive_view(rec: str, checks: list[dict], blocking: list[str]) -> dict:
    order = {"FAIL": 0, "WARN": 1}
    flagged = sorted((c for c in checks if c["status"] in order),
                     key=lambda c: (c["id"] not in blocking, order[c["status"]], c["id"]))
    issues = [{"id": c["id"], "status": c["status"], "blocking": c["id"] in blocking,
               "short": c.get("short") or ISSUE_SHORT.get(c["id"]) or c["check"],
               "detail": c.get("fix") or c["evidence"], "citation": c["citation"]} for c in flagged]
    passed = [c for c in checks if c["status"] == "PASS"]
    highlights = [c.get("good") or POSITIVE_SHORT[c["id"]] for c in passed if c.get("good") or c["id"] in POSITIVE_SHORT][:5]
    applicable = sum(1 for c in checks if c["status"] != "N/A")
    if rec == "READY TO APPROVE":
        headline = (f"All {applicable} applicable checks passed" if not issues
                    else f"{len(passed)} of {applicable} checks passed \u00b7 {issues[0]['short']}")
    else:
        headline = " · ".join(i["short"] for i in issues[:2]) + (f" · +{len(issues) - 2} more" if len(issues) > 2 else "")
    return {"headline": headline, "issues": issues, "highlights": highlights,
            "checksPassed": len(passed), "checksApplicable": applicable}


def _display_title(title: str) -> tuple[str, str | None]:
    m = re.match(r"^(CAPEX|OPEX) \d{4}_ (.+)$", title)
    return (m.group(2), m.group(1)) if m else (title, None)


def run_checks(state: dict, system: str, item_id: str, today: date) -> dict:
    if system == "memo":
        memo = memo_portal.find_memo(state, item_id)
        if not memo:
            raise ValueError(f"Memo '{item_id}' not found.")
        checks = memo_checks(state, memo)
        flags = _security_flags(state, memo["Attachments"])
        total = memo_portal.memo_total_aed(state, memo)
        item = {"id": memo["MemoId"], "reference": memo["ReferenceNumber"], "title": memo["Title"],
                "vendor": memo["PoLines"][0]["VendorName"], "stage": memo["CurrentStage"]}
        item["displayTitle"], item["category"] = _display_title(memo["Title"])
        item["typeLabel"] = memo["MemoType"]
        route = memo["ApprovalRoute"]
        sla = sla_status(date.fromisoformat(memo["StageEnteredOn"]), today) if memo["CurrentStage"] == "CTSO" else None
        checks = rules.apply("memo", checks, {
            "amountAed": total, "memoType": memo["MemoType"], "vendorSelection": memo.get("VendorSelection"),
            "contractType": memo.get("ContractType"), "vendor": item["vendor"], "title": memo["Title"],
            "itemTypes": sorted({l.get("ItemType") for l in memo["PoLines"] if l.get("ItemType")}),
            "rejectionCount": memo.get("RejectionCount", 0), "daysAtStage": (sla or {}).get("daysAtStage", 0),
            "attachments": _attachment_types(state, memo["Attachments"])})
        route_steps = _memo_route_steps(memo, checks, total)
    elif system == "invoice":
        inv = fo.find_invoice(state, item_id)
        if not inv:
            raise ValueError(f"Invoice '{item_id}' not found.")
        checks = invoice_checks(state, inv, today)
        flags = _security_flags(state, inv["Attachments"])
        total = round(inv["InvoiceTotal"] * state["fx"][inv["Currency"]], 2)
        po = fo.find_po(state, inv["PurchaseOrder"])
        item = {"id": inv["InvoiceId"], "reference": inv["InvoiceNumber"], "title": inv["Description"],
                "vendor": inv["VendorName"], "purchaseOrder": inv["PurchaseOrder"], "memoId": po["MemoId"] if po else None}
        item["displayTitle"] = re.sub(r" (\d{4})-(\d{2})$", lambda m: date(int(m.group(1)), int(m.group(2)), 1).strftime(" - %B %Y"),
                                      inv["Description"])
        item["category"] = po["ExpenseType"].split(" ")[0] if po else None
        item["typeLabel"] = (f"Vendor invoice{' - ' + inv['MilestoneRef'] if inv.get('MilestoneRef') else ''}" if inv.get("PurchaseOrder")
                             else "Vendor invoice - no PO (email authorisation)")
        route = [w["Step"] for w in fo.work_items(state, inv["InvoiceId"])]
        cur = fo.current_step(state, inv["InvoiceId"])
        item["stage"] = cur["Step"] if cur else inv["Status"]
        sla = sla_status(date.fromisoformat(cur["AssignedOn"]), today) if cur and cur["Step"] == "CTSO" else None
        checks = rules.apply("invoice", checks, {
            "amountAed": total, "netAmount": inv["NetAmount"], "currency": inv["Currency"], "vendor": inv["VendorName"],
            "description": inv["Description"], "itemType": (po or {}).get("ProcurementCategory") or (po or {}).get("ExpenseType"),
            "milestone": inv.get("MilestoneRef"), "hasPo": bool(inv.get("PurchaseOrder")),
            "daysAtStage": (sla or {}).get("daysAtStage", 0), "attachments": _attachment_types(state, inv["Attachments"])})
        route_steps = _invoice_route_steps(state, inv, checks)
    else:
        raise ValueError("system must be 'memo' or 'invoice'.")
    rec, blocking = recommend(system, checks)
    counts = Counter(c["status"] for c in checks)
    requirements = requirement_checklist(checks) if system == "invoice" else None
    return {
        "system": system,
        "item": item,
        "amountAed": total,
        "approvalRoute": route,
        "routeSteps": route_steps,
        "sla": sla,
        "recommendation": rec,
        "blockingFindings": blocking,
        **_executive_view(rec, checks, blocking),
        "requirements": requirements,
        "requirementsMet": sum(r["status"] in ("PASS", "N/A") for r in requirements) if requirements else None,
        "summary": {k: counts.get(k, 0) for k in ("PASS", "WARN", "FAIL", "N/A")},
        "checks": checks,
        "securityFlags": flags,
        "guides": GUIDES,
    }


def draft_comment(result: dict) -> dict:
    """Deterministic decision comment built from check findings."""
    system, rec = result["system"], result["recommendation"]
    issues = [c for c in result["checks"] if c["status"] in ("FAIL", "WARN") and c.get("fix")]
    lines = [f"{i}. {c['fix']} [{c['id']}]" for i, c in enumerate(issues, 1)]
    for flag in result.get("securityFlags", []):
        lines.append(f"{len(lines) + 1}. Remove the non-contractual instruction text found in {flag['title']}.")
    if rec in ("RETURN", "REQUEST CHANGE"):
        action = "return" if system == "memo" else "requestChange"
        intro = ("Returned for correction. Please address the following and resubmit:" if system == "memo"
                 else "Request change. Please correct the following and resubmit:")
    elif rec == "REVIEW CAREFULLY":
        action = "return" if system == "memo" else "requestChange"
        intro = "Please clarify the following before CTSO approval:"
    else:
        action = "approve"
        intro = "Reviewed against the DoA route and the guide checklist; approved." + (" Noted for follow-up:" if lines else "")
    return {"recommendedAction": action, "comment": "\n".join([intro, *lines]).strip()}
