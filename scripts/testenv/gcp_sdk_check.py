"""Check the portable GCP backend using the test service account key.

Usage: uv run python scripts/testenv/gcp_sdk_check.py
"""

from __future__ import annotations

import json
from pathlib import Path

from onoff.providers.gcp_sdk import GcpSdkProvider
from onoff.settings import SettingsStore
from onoff.storage import StateStore, get_data_dir

PROJECT = "okamo1-153103"


def main() -> None:
    info = json.loads((get_data_dir() / "sa.json").read_text(encoding="utf-8"))
    provider = GcpSdkProvider(PROJECT, info, StateStore())
    print("auth:", provider.check_auth())
    always = SettingsStore().load().filter.always_include
    for res in provider.list_resources(print):
        if res.tags.get("onoff") == "managed" or any(p in res.id for p in always):
            print(" target:", res.kind, res.name, res.status, res.state)


if __name__ == "__main__":
    main()
