"""Credential helpers for the portable (SDK) backend.

Credentials live in the encrypted :class:`onoff.vault.Vault`, keyed by
``<provider>:<account>``.  The account is the AWS profile name, the GCP project
or the Azure subscription ID, matching the provider labels used by the GUI.
"""

from __future__ import annotations

import json
import re
from typing import Any

from onoff.vault import Vault

GUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def is_subscription_id(value: str) -> bool:
    return bool(GUID_RE.match((value or "").strip()))


def discover_azure_subscriptions(tenant_id: str, client_id: str,
                                 client_secret: str) -> list[tuple[str, str]]:
    """Return [(subscriptionId, displayName)] visible to the service principal."""
    import msal
    import requests

    app = msal.ConfidentialClientApplication(
        client_id,
        authority=f"https://login.microsoftonline.com/{tenant_id}",
        client_credential=client_secret,
    )
    result = app.acquire_token_for_client(scopes=["https://management.azure.com/.default"])
    if "access_token" not in result:
        raise ValueError(result.get("error_description") or result.get("error") or "login failed")
    response = requests.get(
        "https://management.azure.com/subscriptions?api-version=2022-12-01",
        headers={"Authorization": f"Bearer {result['access_token']}"},
        timeout=30,
    )
    if response.status_code >= 400:
        raise ValueError(response.text[:300])
    return [
        (s.get("subscriptionId", ""), s.get("displayName", ""))
        for s in response.json().get("value", [])
    ]

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "aws": ("access_key_id", "secret_access_key"),
    "gcp": ("client_email", "private_key"),
    "azure": ("tenant_id", "client_id", "client_secret"),
}


def vault_key(provider: str, account: str) -> str:
    return f"{provider}:{account}"


def parse_gcp_service_account(text: str) -> dict[str, Any]:
    """Validate a service-account JSON document and keep only what we need."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("The service account key is not valid JSON.") from exc
    if data.get("type") != "service_account":
        raise ValueError('Expected a service account key (type must be "service_account").')
    for field in REQUIRED_FIELDS["gcp"]:
        if not data.get(field):
            raise ValueError(f"The service account key is missing {field}.")
    return {
        "client_email": data["client_email"],
        "private_key": data["private_key"],
        "token_uri": data.get("token_uri") or "https://oauth2.googleapis.com/token",
        "project_id": data.get("project_id", ""),
        "private_key_id": data.get("private_key_id", ""),
    }


class CredentialStore:
    def __init__(self, vault: Vault) -> None:
        self.vault = vault

    def get(self, provider: str, account: str) -> dict[str, Any] | None:
        data = self.vault.get(vault_key(provider, account))
        if not data:
            return None
        return data

    def set(self, provider: str, account: str, values: dict[str, Any]) -> None:
        missing = [f for f in REQUIRED_FIELDS.get(provider, ()) if not values.get(f)]
        if missing:
            raise ValueError(f"Missing fields for {provider}: {', '.join(missing)}")
        self.vault.put(vault_key(provider, account), values)

    def delete(self, provider: str, account: str) -> None:
        self.vault.remove(vault_key(provider, account))

    def has(self, provider: str, account: str) -> bool:
        return self.get(provider, account) is not None

    def accounts(self) -> list[str]:
        return self.vault.keys()
