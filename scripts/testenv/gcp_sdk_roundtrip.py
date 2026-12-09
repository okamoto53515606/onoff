"""Round-trip test for the portable GCP backend.

Usage: uv run python scripts/testenv/gcp_sdk_roundtrip.py [stop|start|verify]
"""

from __future__ import annotations

import json
import sys

from onoff.providers.gcp_sdk import GcpSdkProvider
from onoff.settings import SettingsStore
from onoff.storage import StateStore, get_data_dir

PROJECT = "okamo1-153103"


def provider() -> GcpSdkProvider:
    info = json.loads((get_data_dir() / "sa.json").read_text(encoding="utf-8"))
    return GcpSdkProvider(PROJECT, info, StateStore())


def tagged(p: GcpSdkProvider):
    always = SettingsStore().load().filter.always_include
    return [
        r for r in p.list_resources()
        if r.tags.get("onoff") == "managed" or any(part in r.id for part in always)
    ]


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "verify"
    p = provider()

    if action == "stop":
        for res in tagged(p):
            print(f"stop  {res.kind:14} {res.name:28} -> {p.stop(res)}")
    elif action == "start":
        for res in tagged(p):
            print(f"start {res.kind:14} {res.name:28} -> {p.start(res)}")
    else:
        for res in tagged(p):
            print(f"{res.kind:14} {res.name:28} {res.status:20} {res.state}")


if __name__ == "__main__":
    main()
