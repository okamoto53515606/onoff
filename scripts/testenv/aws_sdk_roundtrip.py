"""Round-trip test for the portable AWS backend.

Usage: uv run python scripts/testenv/aws_sdk_roundtrip.py [stop|start|verify]
"""

from __future__ import annotations

import json
import sys

from onoff.providers.aws_sdk import AwsSdkProvider
from onoff.storage import StateStore, get_data_dir

PROFILE = "onoff-test-1"


def provider() -> AwsSdkProvider:
    keys = json.loads((get_data_dir() / "aws_test_keys.json").read_text(encoding="utf-8"))
    entry = next(k for k in keys if k["profile"] == PROFILE)
    credentials = {
        "access_key_id": entry["access_key_id"],
        "secret_access_key": entry["secret_access_key"],
    }
    return AwsSdkProvider(PROFILE, credentials, StateStore())


def tagged(p: AwsSdkProvider):
    return [r for r in p.list_resources() if r.tags.get("onoff") == "managed"]


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "verify"
    p = provider()

    if action == "stop":
        for res in tagged(p):
            print(f"stop  {res.kind:12} {res.name:32} -> {p.stop(res)}")
    elif action == "start":
        for res in tagged(p):
            print(f"start {res.kind:12} {res.name:32} -> {p.start(res)}")
    else:
        for res in tagged(p):
            print(f"{res.kind:12} {res.name:32} {res.status:22} {res.state}")


if __name__ == "__main__":
    main()
