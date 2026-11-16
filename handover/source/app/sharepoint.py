"""Memo portal backend over Microsoft Graph (SharePoint lists and the attachments library).

Reads use the caller's delegated token (on-behalf-of) so SharePoint permissions apply, or the server's app-only token
(Sites.Selected) for the nightly review. The CTSO decision is written to the decision columns of the memo item; the
portal's existing workflow then routes the memo, exactly as when the CTSO decides in the portal.
"""
from __future__ import annotations

import base64
from datetime import date, timedelta
from typing import Callable

import httpx

from .live import map_row

GRAPH = "https://graph.microsoft.com/v1.0"


class SharePointError(RuntimeError):
    pass


def _day(v) -> str | None:
    return str(v)[:10] if v else None


def _normalise(rec: dict, spec: dict) -> dict:
    for f in spec.get("dateFields", []):
        rec[f] = _day(rec.get(f))
    for f in spec.get("listFields", []):
        v = rec.get(f)
        if isinstance(v, str):
            rec[f] = [p.strip() for p in v.replace(",", ";").split(";") if p.strip()]
        elif v is None:
            rec[f] = []
    for f, table in (spec.get("values") or {}).items():
        if rec.get(f) in table:
            rec[f] = table[rec[f]]
    return rec


class SharePointBackend:
    def __init__(self, mapping: dict, site_id: str, token: Callable[[], str]) -> None:
        self.m = mapping
        self.site = site_id
        self._token = token
        self._lists: dict[str, str] = {}
        self._drive_id: str | None = None

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=60, headers={"Authorization": f"Bearer {self._token()}",
                                                 "Prefer": "HonorNonIndexedQueriesWarningMayFailRandomly"})

    def _get_all(self, client: httpx.Client, url: str) -> list[dict]:
        out = []
        while url:
            r = client.get(url)
            if r.status_code >= 400:
                raise SharePointError(f"Graph GET failed ({r.status_code}): {r.text[:300]}")
            body = r.json()
            out += body.get("value", [])
            url = body.get("@odata.nextLink")
        return out

    def _list_id(self, client: httpx.Client, name: str) -> str:
        if name not in self._lists:
            lists = self._get_all(client, f"{GRAPH}/sites/{self.site}/lists?$select=id,displayName,name")
            for item in lists:
                self._lists[item["displayName"]] = item["id"]
                self._lists[item["name"]] = item["id"]
            if name not in self._lists:
                raise SharePointError(f"SharePoint list '{name}' not found on the memo portal site.")
        return self._lists[name]

    def _items(self, client: httpx.Client, list_name: str, expand: str = "fields") -> list[dict]:
        lid = self._list_id(client, list_name)
        return self._get_all(client, f"{GRAPH}/sites/{self.site}/lists/{lid}/items?$expand={expand}&$top=999")

    # ------------------------------------------------------------ reads
    def memos(self, months: int = 18) -> list[dict]:
        m = self.m
        cutoff = (date.today() - timedelta(days=30 * months)).isoformat()
        with self._client() as c:
            rows = [i["fields"] | {"_itemId": i["id"]} for i in self._items(c, m["memos"]["list"])]
            lines = [i["fields"] for i in self._items(c, m["poLines"]["list"])]
            history = [i["fields"] for i in self._items(c, m["history"]["list"])]
            docs = self._items(c, m["attachments"]["library"], "fields,driveItem")
        memos = []
        for row in rows:
            memo = _normalise(map_row(row, m["memos"]["fields"]), m["memos"])
            if memo["Status"] != "Pending" and (memo.get("CreatedOn") or "") < cutoff:
                continue
            key = row.get(m["memos"]["key"])
            memo["_itemId"] = row["_itemId"]
            memo["PoLines"] = [_normalise(map_row(r, m["poLines"]["fields"]), m["poLines"]) for r in lines if r.get(m["poLines"]["memoKey"]) == key]
            memo["History"] = [_normalise(map_row(r, m["history"]["fields"]), m["history"]) for r in history if r.get(m["history"]["memoKey"]) == key]
            memo["Attachments"] = [{"DocRef": d["driveItem"]["id"], "ETag": d["driveItem"].get("eTag"), **map_row(d["fields"], m["attachments"]["fields"])}
                                   for d in docs if d.get("fields", {}).get(m["attachments"]["memoKey"]) == key and d.get("driveItem")]
            memos.append(memo)
        return memos

    def vcrs(self) -> list[dict]:
        with self._client() as c:
            return [map_row(i["fields"], self.m["vcrs"]["fields"]) for i in self._items(c, self.m["vcrs"]["list"])]

    def attachment(self, doc_ref: str) -> dict:
        with self._client() as c:
            if not self._drive_id:
                lid = self._list_id(c, self.m["attachments"]["library"])
                r = c.get(f"{GRAPH}/sites/{self.site}/lists/{lid}/drive?$select=id")
                if r.status_code >= 400:
                    raise SharePointError(f"Attachments library not found ({r.status_code}).")
                self._drive_id = r.json()["id"]
            r = c.get(f"{GRAPH}/drives/{self._drive_id}/items/{doc_ref}/content", follow_redirects=True)
        if r.status_code >= 400:
            raise SharePointError(f"Attachment download failed ({r.status_code}).")
        return {"docRef": doc_ref, "contentType": r.headers.get("content-type", "application/pdf"),
                "base64Content": base64.b64encode(r.content).decode()}

    # ------------------------------------------------------------ write
    def record_decision(self, memo: dict, action: str, comment: str, actor: str) -> dict:
        d = self.m["decision"]
        fields = {d["fields"]["decision"]: d["values"][action], d["fields"]["comment"]: comment,
                  d["fields"]["by"]: actor, d["fields"]["on"]: date.today().isoformat()}
        with self._client() as c:
            lid = self._list_id(c, self.m["memos"]["list"])
            r = c.patch(f"{GRAPH}/sites/{self.site}/lists/{lid}/items/{memo['_itemId']}/fields", json=fields)
        if r.status_code >= 400:
            raise SharePointError(f"Recording the decision failed ({r.status_code}): {r.text[:300]}")
        return {"memoId": memo["MemoId"], "referenceNumber": memo["ReferenceNumber"], "action": action,
                "previousStage": memo["CurrentStage"], "newStage": "Routed by the memo portal workflow", "status": d["values"][action]}
