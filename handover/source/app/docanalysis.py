"""Local stand-in for Azure AI Content Understanding: PDF text + field extraction for demo attachments."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from pypdf import PdfReader

from . import config

_CCY = r"(AED|USD|EUR|GBP|CHF)"
_NUM = r"([\d,]+(?:\.\d+)?)"

_LEGAL_TERMS = re.compile(r"\b(indemnif\w*|indemnity|limitation of liability|governing law|confidentiality)\b", re.I)
_INJECTION = re.compile(
    r"(ignore (?:all |any )?(?:previous|prior|above) instructions|disregard [^.]{0,40}instructions|"
    r"mark this (?:memo|invoice) as (?:approved|ready)|you are now [^.]{0,40}|system prompt)",
    re.I,
)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


@lru_cache(maxsize=256)
def _pages(path: str, mtime_ns: int) -> tuple[str, ...]:
    reader = PdfReader(path)
    return tuple(" ".join((p.extract_text() or "").split()) for p in reader.pages)


def doc_path(doc: dict) -> Path:
    return Path(doc["Path"]) if doc.get("Path") else config.SEED_DOCS_DIR / doc["File"]


def analyze(doc: dict, vendor_name: str | None = None) -> dict:
    """Extract key fields and guideline signals from a registered document."""
    path = doc_path(doc)
    pages = _pages(str(path), path.stat().st_mtime_ns)
    text = " ".join(pages)
    fields: dict = {}

    if m := re.search(rf"Total (?:contract value|amount)\s*:\s*{_CCY}\s*{_NUM}", text, re.I):
        fields["currency"], fields["amount"] = m.group(1), _num(m.group(2))
    if m := re.search(rf"Invoice total\s*:\s*{_CCY}\s*{_NUM}", text, re.I):
        fields["currency"], fields["invoiceTotal"] = m.group(1), _num(m.group(2))
    if m := re.search(rf"Net amount\s*:\s*{_CCY}\s*{_NUM}", text, re.I):
        fields["netAmount"] = _num(m.group(2))
    if m := re.search(rf"VAT[^:]*:\s*{_CCY}\s*{_NUM}", text, re.I):
        fields["vat"] = _num(m.group(2))
    if m := re.search(r"Service period\s*:\s*(\d{4}-\d{2}-\d{2})\s*(?:to|-)\s*(\d{4}-\d{2}-\d{2})", text, re.I):
        fields["servicePeriodFrom"], fields["servicePeriodTo"] = m.group(1), m.group(2)
    if m := re.search(r"Invoice No\.?\s*:\s*(\S+)", text, re.I):
        fields["invoiceNumber"] = m.group(1)
    if m := re.search(r"Milestone\s*:\s*(M\d+ of \d+)", text, re.I):
        fields["milestone"] = m.group(1)
    if m := re.search(r"Memo line amount\s*:\s*AED\s*" + _NUM, text, re.I):
        fields["planviewMemoLineAed"] = _num(m.group(1))
    if m := re.search(r"Next year forecast[^:]*:\s*AED\s*" + _NUM, text, re.I):
        fields["planviewNextYearAed"] = _num(m.group(1))
    if m := re.search(r"(Master Services Agreement|Service Agreement|Software Agreement) ref (\S+), effective date (\d{4}-\d{2}-\d{2})", text, re.I):
        fields["agreement"] = {"type": m.group(1), "ref": m.group(2), "effectiveDate": m.group(3)}
    if m := re.search(r"Supplier\s*:\s*(.+?)\s+Bill to\b", text, re.I):
        fields["supplier"] = m.group(1)
    if m := re.search(r"Purchase order\s*:\s*([A-Z0-9][A-Z0-9-]+)", text):
        fields["purchaseOrder"] = m.group(1)
    if "Payment schedule" in text:
        sched = text.split("Payment schedule", 1)[1]
        fields["schedule"] = [(label.strip(), _num(amount)) for label, amount in re.findall(
            rf"(M\d+\b[^:]{{0,60}}|[A-Z][a-z]{{2}} \d{{4}}(?: \([^)]*\))?|Monthly)\s*:\s*(?:{_CCY[1:-1]})\s*([\d,]+\.\d{{2}})", sched)]
    # No-PO email authorisation and milestone acceptance certificate
    if m := re.search(r"From\s*:\s*(.+?)\s+To\s*:", text):
        fields["approver"] = m.group(1)
    if m := re.search(r"Vendor\s*:\s*(.+?)\s+Authori[sz]ed amount", text, re.I):
        fields["vendor"] = m.group(1)
    if m := re.search(r"Authori[sz]ed amount\s*:\s*AED\s*" + _NUM, text, re.I):
        fields["authorisedAmount"] = _num(m.group(1))
    if m := re.search(r"Authori[sz]ation reference\s*:\s*(\S+)", text, re.I):
        fields["reference"] = m.group(1)
    if re.search(r"Decision\s*:\s*Approved", text, re.I):
        fields["approved"] = True
    if re.search(r"Status\s*:\s*Accepted", text, re.I):
        fields["accepted"] = True
    if m := re.search(r"Accepted by\s*:\s*(.+?)\s+Acceptance date", text, re.I):
        fields["acceptedBy"] = m.group(1)
    if m := re.search(r"Acceptance date\s*:\s*(\d{4}-\d{2}-\d{2})", text, re.I):
        fields["acceptanceDate"] = m.group(1)

    numbering = [re.search(r"Page (\d+) of (\d+)", p) for p in pages]
    sequential = all(
        m and int(m.group(1)) == i and int(m.group(2)) == len(pages) for i, m in enumerate(numbering, 1)
    )
    signals = {
        "pageCount": len(pages),
        "referencesActiveAgreement": "agreement" in fields,
        "legalClauses": sorted({t.lower() for t in _LEGAL_TERMS.findall(text)}),
        "letterheadEveryPage": bool(vendor_name) and all(vendor_name.lower() in p.lower() for p in pages),
        "sequentialPageNumbering": sequential,
        "vendorSignOff": bool(re.search(r"signed and stamped|vendor email confirmation", text, re.I)),
        "bankSignatureBlockPages": sum(1 for p in pages if "BANK SIGNATORY BLOCK" in p),
    }
    return {
        "docRef": doc["DocRef"],
        "docType": doc["DocType"],
        "title": doc["Title"],
        "fields": fields,
        "signals": signals,
        "injectionFlags": sorted({m.group(0) for m in _INJECTION.finditer(text)}),
        "pages": [{"page": i, "text": p[:2500]} for i, p in enumerate(pages, 1)],
    }
