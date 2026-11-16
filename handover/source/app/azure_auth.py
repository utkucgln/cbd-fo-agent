"""Azure credentials and Azure OpenAI clients configured from the environment.

Credential selection: AKS workload identity (AZURE_FEDERATED_TOKEN_FILE), managed identity (Container Apps / VMs)
or the developer's Azure CLI login. API keys are used only when AZURE_OPENAI_AUTH / AZURE_REALTIME_AUTH = api-key,
typically the Citadel AI gateway subscription key.
"""
from __future__ import annotations

import os
import threading
import time
from functools import lru_cache

from azure.core.credentials import TokenCredential
from azure.identity import AzureCliCredential, ManagedIdentityCredential, WorkloadIdentityCredential
from openai import AzureOpenAI

from . import config


@lru_cache(maxsize=1)
def credential() -> TokenCredential:
    if os.getenv("AZURE_FEDERATED_TOKEN_FILE"):
        return WorkloadIdentityCredential()
    # IDENTITY_ENDPOINT alone is not enough: Azure Arc-enabled laptops set it too.
    if os.getenv("CONTAINER_APP_NAME") or os.getenv("USE_MANAGED_IDENTITY", "").lower() == "true":
        return ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID") or None)
    return AzureCliCredential(tenant_id=config.AZURE_TENANT_ID, process_timeout=60)


class TokenProvider:
    """Bearer token for one scope, cached until shortly before expiry."""

    def __init__(self, scope: str) -> None:
        self._scope = scope
        self._token = None
        self._lock = threading.Lock()

    def __call__(self) -> str:
        with self._lock:
            if self._token is None or self._token.expires_on - time.time() < 300:
                self._token = credential().get_token(self._scope)
            return self._token.token


_openai_token = TokenProvider(config.AZURE_OPENAI_TOKEN_SCOPE)


def openai_client(timeout: float = 120) -> AzureOpenAI:
    if config.AZURE_OPENAI_AUTH == "api-key":
        if not config.AZURE_OPENAI_API_KEY:
            raise RuntimeError("AZURE_OPENAI_AUTH=api-key but AZURE_OPENAI_API_KEY is empty.")
        return AzureOpenAI(azure_endpoint=config.AZURE_OPENAI_ENDPOINT, api_version=config.AZURE_OPENAI_API_VERSION,
                           api_key=config.AZURE_OPENAI_API_KEY, max_retries=3, timeout=timeout)
    return AzureOpenAI(azure_endpoint=config.AZURE_OPENAI_ENDPOINT, api_version=config.AZURE_OPENAI_API_VERSION,
                       azure_ad_token_provider=_openai_token, max_retries=3, timeout=timeout)


def realtime_headers() -> dict[str, str]:
    """Auth header for the realtime REST calls (client_secrets)."""
    if config.AZURE_REALTIME_AUTH == "api-key":
        if not config.AZURE_REALTIME_API_KEY:
            raise RuntimeError("AZURE_REALTIME_AUTH=api-key but AZURE_REALTIME_API_KEY is empty.")
        return {"api-key": config.AZURE_REALTIME_API_KEY}
    return {"Authorization": f"Bearer {_openai_token()}"}
