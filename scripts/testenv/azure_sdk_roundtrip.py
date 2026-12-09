"""Round-trip test for the portable Azure backend.

Usage: uv run python scripts/testenv/azure_sdk_roundtrip.py [stop|start|verify]
"""

from __future__ import annotations

import json
import sys

from onoff.providers.azure_sdk import AzureSdkProvider
from onoff.storage import StateStore, get_data_dir

SUBSCRIPTION = "9f05b316-4dda-41ce-9ba6-04851d7549ce"


def provider() -> AzureSdkProvider:
    raw = json.loads((get_data_dir() / "sp.json").read_text(encoding="utf-8"))
    credentials = {
        "tenant_id": raw["tenant"],
        "client_id": raw["appId"],
        "client_secret": raw["password"],
    }
    return AzureSdkProvider(SUBSCRIPTION, credentials, StateStore())


def tagged(p: AzureSdkProvider):
    return [r for r in p.list_resources() if r.tags.get("onoff") == "managed"]


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "verify"
    p = provider()

    if action == "stop":
        for res in tagged(p):
            print(f"stop  {res.kind:14} {res.name:24} -> {p.stop(res)}")
    elif action == "start":
        for res in tagged(p):
            print(f"start {res.kind:14} {res.name:24} -> {p.start(res)}")
    else:
        for res in tagged(p):
            print(f"{res.kind:14} {res.name:24} {res.status:20} {res.state}")


if __name__ == "__main__":
    main()
