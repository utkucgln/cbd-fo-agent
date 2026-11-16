"""Policy knowledge: the CBD guides D1-D3 plus the check catalogue.

KNOWLEDGE_MODE=local (default): in-process BM25 over the guide pages. KNOWLEDGE_MODE=foundry-iq: a Foundry IQ knowledge
base on Azure AI Search, created from the same passages by scripts/build_foundry_iq.py.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

import httpx
from pypdf import PdfReader

from . import azure_auth, checks, config

_GUIDE_FILES = {
    "D1": "Memo and LPO Issuance User Guide",
    "D2": "Invoice Approval User Guide",
    "D3": "Memo Portal User Guide",
}
_STOP = set("the a an and or of to for in on is are be by with as if any this that it at from which what who must should".split())


def _stem(t: str) -> str:
    for suffix in ("ations", "ation", "ings", "ing", "ies", "ed", "es", "s"):
        if t.endswith(suffix) and len(t) - len(suffix) >= 3:
            return t[: -len(suffix)]
    return t


def _tokens(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP]


class PolicyIndex:
    def __init__(self) -> None:
        self.passages: list[dict] = []
        for doc_id, prefix in _GUIDE_FILES.items():
            path = next(config.GUIDES_DIR.glob(f"{prefix}*.pdf"), None)
            if not path:
                continue
            for i, page in enumerate(PdfReader(str(path)).pages, 1):
                text = " ".join((page.extract_text() or "").split())
                if len(text) > 60:
                    self.passages.append({"doc": doc_id, "guide": checks.GUIDES[doc_id], "page": i, "text": text})
        for cid, (title, ctype, cite) in checks.CATALOGUE.items():
            self.passages.append({"doc": "CAT", "guide": "Agent check catalogue (scope section 5)", "page": None,
                                  "text": f"{cid}: {title}. Type: {ctype}. Source: {cite}."})
        self._docs = [Counter(_tokens(p["text"])) for p in self.passages]
        self._len = [sum(d.values()) for d in self._docs]
        self._avg = sum(self._len) / max(1, len(self._len))
        df: Counter = Counter()
        for d in self._docs:
            df.update(d.keys())
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def search(self, query: str, k: int = 5) -> list[dict]:
        q = _tokens(query)
        scores = []
        for i, d in enumerate(self._docs):
            s = 0.0
            for t in q:
                if t in d:
                    tf = d[t]
                    s += self._idf[t] * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * self._len[i] / self._avg))
            if s > 0:
                scores.append((s, i))
        scores.sort(reverse=True)
        out = []
        for s, i in scores[:k]:
            p = self.passages[i]
            cite = f"{p['doc']} p{p['page']}" if p["page"] else "Check catalogue"
            out.append({"citation": cite, "guide": p["guide"], "page": p["page"], "score": round(s, 2), "text": p["text"][:1800]})
        return out


@lru_cache(maxsize=1)
def _local() -> PolicyIndex:
    return PolicyIndex()


class FoundryIQ:
    """Foundry IQ knowledge base (Azure AI Search agentic retrieval) built by scripts/build_foundry_iq.py."""

    def __init__(self) -> None:
        self._token = None if config.FOUNDRY_IQ_API_KEY else azure_auth.TokenProvider("https://search.azure.com/.default")

    def _headers(self) -> dict[str, str]:
        return {"api-key": config.FOUNDRY_IQ_API_KEY} if config.FOUNDRY_IQ_API_KEY else {"Authorization": f"Bearer {self._token()}"}

    def search(self, query: str, k: int = 5) -> list[dict]:
        body = {"intents": [{"type": "semantic", "search": query}],
                "knowledgeSourceParams": [{"knowledgeSourceName": config.FOUNDRY_IQ_KNOWLEDGE_SOURCE, "kind": "searchIndex",
                                           "includeReferences": True, "includeReferenceSourceData": True}],
                "maxRuntimeInSeconds": 30, "maxOutputSizeInTokens": 6000}
        url = (f"{config.FOUNDRY_IQ_ENDPOINT}/knowledgebases/{config.FOUNDRY_IQ_KNOWLEDGE_BASE}/retrieve"
               f"?api-version={config.FOUNDRY_IQ_API_VERSION}")
        r = httpx.post(url, json=body, headers=self._headers(), timeout=45)
        if r.status_code >= 400:
            raise RuntimeError(f"Foundry IQ retrieve failed ({r.status_code}): {r.text[:300]}")
        return passages_from_retrieve(r.json(), k)


def passages_from_retrieve(payload: dict, k: int) -> list[dict]:
    refs = sorted(payload.get("references") or [], key=lambda x: -(x.get("rerankerScore") or 0))
    out = []
    for ref in refs[:k]:
        sd = ref.get("sourceData") or {}
        out.append({"citation": sd.get("citation") or "Knowledge base", "guide": sd.get("guide"), "page": sd.get("page"),
                    "score": round(float(ref.get("rerankerScore") or 0), 2), "text": (sd.get("content") or "")[:1800]})
    return out


@lru_cache(maxsize=1)
def index() -> PolicyIndex | FoundryIQ:
    return FoundryIQ() if config.KNOWLEDGE_MODE == "foundry-iq" else _local()


def documents() -> list[dict]:
    """Passages to upload to the Foundry IQ index: one per guide page plus one per check."""
    out = []
    for p in _local().passages:
        key = f"{p['doc']}-p{p['page']}" if p["page"] else f"CAT-{p['text'].split(':', 1)[0]}"
        out.append({"id": key, "doc": p["doc"], "guide": p["guide"], "page": p["page"],
                    "citation": f"{p['doc']} p{p['page']}" if p["page"] else "Check catalogue", "content": p["text"]})
    return out
