"""Build the Foundry IQ knowledge base for the CTSO approvals agent on Azure AI Search.

Creates (or updates) a search index with one passage per guide page (D1-D3) and per check, a searchIndex knowledge
source over it, and a knowledge base, then runs a test retrieval. Uses the Search REST API 2026-04-01 (GA).

    python scripts/build_foundry_iq.py --endpoint https://<search>.search.windows.net [--api-key <admin-key>]

Without --api-key the script uses your Azure CLI sign-in; you need Search Service Contributor and Search Index Data
Contributor on the service. The search service needs semantic ranker enabled.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import azure_auth, config, policy  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--endpoint", default=config.FOUNDRY_IQ_ENDPOINT, help="https://<search>.search.windows.net")
    p.add_argument("--api-key", default="", help="Admin key (omit to use Entra ID)")
    p.add_argument("--index", default=config.FOUNDRY_IQ_INDEX)
    p.add_argument("--knowledge-source", default=config.FOUNDRY_IQ_KNOWLEDGE_SOURCE)
    p.add_argument("--knowledge-base", default=config.FOUNDRY_IQ_KNOWLEDGE_BASE)
    p.add_argument("--api-version", default=config.FOUNDRY_IQ_API_VERSION)
    a = p.parse_args()
    if not a.endpoint:
        p.error("--endpoint (or FOUNDRY_IQ_ENDPOINT) is required")
    base, v = a.endpoint.rstrip("/"), a.api_version
    headers = {"api-key": a.api_key} if a.api_key else {"Authorization": f"Bearer {azure_auth.TokenProvider('https://search.azure.com/.default')()}"}

    with httpx.Client(timeout=120, headers=headers) as c:
        def put(path: str, body: dict) -> None:
            r = c.put(f"{base}/{path}?api-version={v}", json=body)
            if r.status_code >= 400:
                raise SystemExit(f"PUT {path} failed ({r.status_code}): {r.text[:600]}")
            print(f"PUT {path}: {r.status_code}")

        put(f"indexes/{a.index}", {
            "name": a.index,
            "fields": [
                {"name": "id", "type": "Edm.String", "key": True, "filterable": True},
                {"name": "content", "type": "Edm.String", "searchable": True, "analyzer": "en.microsoft"},
                {"name": "citation", "type": "Edm.String", "filterable": True},
                {"name": "guide", "type": "Edm.String", "searchable": True, "filterable": True},
                {"name": "doc", "type": "Edm.String", "filterable": True, "facetable": True},
                {"name": "page", "type": "Edm.Int32", "filterable": True},
            ],
            "semantic": {"defaultConfiguration": "default", "configurations": [{
                "name": "default",
                "prioritizedFields": {"titleField": {"fieldName": "guide"}, "prioritizedContentFields": [{"fieldName": "content"}]},
            }]},
        })

        docs = policy.documents()
        r = c.post(f"{base}/indexes/{a.index}/docs/index?api-version={v}",
                   json={"value": [{"@search.action": "mergeOrUpload", **d} for d in docs]})
        if r.status_code >= 400:
            raise SystemExit(f"Upload failed ({r.status_code}): {r.text[:600]}")
        print(f"Uploaded {len(docs)} passages")

        put(f"knowledge-sources/{a.knowledge_source}", {
            "name": a.knowledge_source, "kind": "searchIndex",
            "description": "CBD Technology approval guides (memo/LPO issuance, invoice approval, memo portal) and the agent check catalogue.",
            "searchIndexParameters": {"searchIndexName": a.index,
                                      "sourceDataFields": [{"name": n} for n in ("id", "content", "citation", "guide", "page")]},
        })
        put(f"knowledgebases/{a.knowledge_base}", {
            "name": a.knowledge_base, "description": "Policy knowledge for the CTSO approvals agent.",
            "knowledgeSources": [{"name": a.knowledge_source}],
        })

    config.FOUNDRY_IQ_ENDPOINT, config.FOUNDRY_IQ_KNOWLEDGE_BASE, config.FOUNDRY_IQ_KNOWLEDGE_SOURCE = base, a.knowledge_base, a.knowledge_source
    config.FOUNDRY_IQ_API_KEY, config.FOUNDRY_IQ_API_VERSION = a.api_key, v
    hits = policy.FoundryIQ().search("Who must approve a single-source memo above AED 500,000?", 3)
    for h in hits:
        print(f"  {h['citation']}: {h['text'][:110]}...")
    print("Foundry IQ knowledge base ready." if hits else "Knowledge base created, but the test query returned no references yet (indexing can take a minute).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
