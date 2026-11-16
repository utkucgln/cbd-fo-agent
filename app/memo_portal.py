"""Mock of the SharePoint-based memo portal (Memos list, PO lines, attachments library)."""
from __future__ import annotations

from datetime import date

from . import confirm

POST_CTSO_GATES = ["CFO", "CEO"]


def find_memo(state: dict, key: str) -> dict | None:
    k = key.strip().upper()
    memos = state["memos"]
    for m in memos:
        if m["MemoId"].upper() == k or m["ReferenceNumber"].upper() == k:
            return m
    matches = [m for m in memos if m["ReferenceNumber"].upper().startswith(k)]
    return matches[0] if len(matches) == 1 else None


def memo_total_aed(state: dict, memo: dict) -> float:
    return round(sum(line["LpoCost"] * state["fx"][line["LpoCcy"]] for line in memo["PoLines"]), 2)


def memo_view(state: dict, memo: dict) -> dict:
    return {**memo, "TotalAed": memo_total_aed(state, memo)}


def pending_memos(state: dict, gate: str = "CTSO") -> list[dict]:
    return [m for m in state["memos"] if m["Status"] == "Pending" and m["CurrentStage"] == gate]


def _next_stage(memo: dict) -> str:
    route = memo["ApprovalRoute"]
    after = route[route.index("CTSO") + 1:] if "CTSO" in route else []
    nxt = [g for g in after if g in POST_CTSO_GATES]
    return nxt[0] if nxt else "IT Finance Final"


def decide(state: dict, memo_id: str, action: str, comment: str, confirmation_token: str, actor: str, today: date) -> dict:
    """Write tool: approve or return a memo at the CTSO gate. Requires a valid confirmation token."""
    memo = find_memo(state, memo_id)
    if not memo:
        raise ValueError(f"Memo {memo_id} not found.")
    if memo["Status"] != "Pending" or memo["CurrentStage"] != "CTSO":
        raise ValueError(f"Memo {memo['MemoId']} is not waiting at the CTSO gate (stage: {memo['CurrentStage']}).")
    confirm.verify_token(confirmation_token, "memo", memo["MemoId"], action, comment)

    previous = memo["CurrentStage"]
    memo["History"].append({"Gate": "CTSO", "Action": "Approved" if action == "approve" else "Returned",
                            "By": actor, "On": today.isoformat(), "Comment": comment})
    if action == "approve":
        memo["CurrentStage"] = _next_stage(memo)
    else:
        memo["CurrentStage"] = "Returned to initiator"
        memo["Status"] = "Returned"
        memo["RejectionCount"] += 1
    memo["StageEnteredOn"] = today.isoformat()
    return {"memoId": memo["MemoId"], "referenceNumber": memo["ReferenceNumber"], "action": action,
            "previousStage": previous, "newStage": memo["CurrentStage"], "status": memo["Status"]}
