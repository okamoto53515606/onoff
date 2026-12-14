"""Build providers from the stored credentials."""

from __future__ import annotations

from onoff.credentials import CredentialStore, is_subscription_id
from onoff.providers.aws_sdk import AwsSdkProvider
from onoff.providers.azure_sdk import AzureSdkProvider
from onoff.providers.base import CloudProvider
from onoff.providers.gcp_sdk import GcpSdkProvider
from onoff.settings import Settings
from onoff.storage import StateStore
from onoff.vault import Vault


def build_providers(settings: Settings, state: StateStore,
                    vault: Vault | None = None) -> list[CloudProvider]:
    if vault is None or not vault.unlocked:
        return []
    credential_store = CredentialStore(vault)
    providers: list[CloudProvider] = []

    def accounts(configured: list[str], provider: str) -> list[str]:
        stored = [k.split(":", 1)[1] for k in credential_store.accounts()
                  if k.startswith(provider + ":")]
        return list(dict.fromkeys([*configured, *stored]))

    for profile in accounts(settings.aws.profiles, "aws"):
        creds = credential_store.get("aws", profile)
        if creds and creds.get("access_key_id"):
            providers.append(AwsSdkProvider(profile, creds, state))

    for project in accounts([settings.gcp.project] if settings.gcp.project else [], "gcp"):
        creds = credential_store.get("gcp", project)
        if creds and creds.get("client_email"):
            providers.append(
                GcpSdkProvider(
                    project, creds, state,
                    default_ingress=settings.gcp.default_cloudrun_ingress,
                )
            )

    subscriptions = [settings.azure.subscription] if settings.azure.subscription else []
    for subscription in accounts(subscriptions, "azure"):
        creds = credential_store.get("azure", subscription)
        if creds and creds.get("client_id") and is_subscription_id(subscription):
            providers.append(AzureSdkProvider(subscription, creds, state))

    return providers
