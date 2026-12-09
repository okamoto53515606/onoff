"""Check the portable Azure backend using the test service principal.

Usage: uv run python scripts/testenv/azure_sdk_check.py
"""

from __future__ import annotations

import json

from onoff.providers.azure_sdk import AzureSdkProvider
from onoff.storage import StateStore, get_data_dir

SUBSCRIPTION = "9f05b316-4dda-41ce-9ba6-04851d7549ce"


def main() -> None:
    raw = json.loads((get_data_dir() / "sp.json").read_text(encoding="utf-8"))
    credentials = {
        "tenant_id": raw["tenant"],
        "client_id": raw["appId"],
        "client_secret": raw["password"],
    }
    provider = AzureSdkProvider(SUBSCRIPTION, credentials, StateStore())
    ok, message = provider.check_auth()
    print("auth:", ok, message.split(" (")[0])
    for res in provider.list_resources(print):
        if res.tags.get("onoff") == "managed":
            print(" target:", res.kind, res.name, res.status, res.state)


if __name__ == "__main__":
    main()
