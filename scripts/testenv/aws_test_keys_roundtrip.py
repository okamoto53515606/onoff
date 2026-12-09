"""Verify stop/start permissions of the test IAM key (one EC2 and one Lambda).

Usage: uv run python scripts/testenv/aws_test_keys_roundtrip.py
"""

from __future__ import annotations

import json

from onoff.providers.aws_sdk import AwsSdkProvider
from onoff.storage import StateStore, get_data_dir


def main() -> None:
    entry = json.loads((get_data_dir() / "aws_test_keys.json").read_text(encoding="utf-8"))[0]
    provider = AwsSdkProvider(
        entry["profile"],
        {"access_key_id": entry["access_key_id"],
         "secret_access_key": entry["secret_access_key"]},
        StateStore(),
    )
    resources = [r for r in provider.list_resources() if r.tags.get("onoff") == "managed"]
    picks = [next(r for r in resources if r.kind == "ec2"),
             next(r for r in resources if r.kind == "lambda")]
    for res in picks:
        print(f"stop  {res.kind:8} {res.name:24} -> {provider.stop(res)}")
    for res in picks:
        print(f"start {res.kind:8} {res.name:24} -> {provider.start(res)}")


if __name__ == "__main__":
    main()
