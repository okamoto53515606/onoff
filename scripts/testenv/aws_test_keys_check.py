"""Verify the two test IAM access keys work with the portable backend.

Usage: uv run python scripts/testenv/aws_test_keys_check.py
"""

from __future__ import annotations

import json

from onoff.providers.aws_sdk import AwsSdkProvider
from onoff.storage import StateStore, get_data_dir


def main() -> None:
    keys = json.loads((get_data_dir() / "aws_test_keys.json").read_text(encoding="utf-8"))
    for entry in keys:
        provider = AwsSdkProvider(
            entry["profile"],
            {"access_key_id": entry["access_key_id"],
             "secret_access_key": entry["secret_access_key"]},
            StateStore(),
        )
        ok, message = provider.check_auth()
        print(entry["profile"], "auth:", ok, message.replace(entry["access_key_id"], "***"))
        if ok:
            resources = provider.list_resources()
            tagged = [r for r in resources if r.tags.get("onoff") == "managed"]
            print("  resources:", len(resources), "tagged:", len(tagged))


if __name__ == "__main__":
    main()
