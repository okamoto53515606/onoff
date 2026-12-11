"""Reproduce the least-privilege bug: list_resources() insists on ec2:DescribeRegions.

Every key in onoff_data/aws_min_keys.json is used with the real provider code:

1. list_resources() -- this is what the GUI calls when an account is selected.
   Any exception here aborts _on_loaded(), so the manual targets are never
   added to the tree and the user only sees an error dialog.
2. The same resource, built the way targets.py builds a manual target, is then
   stopped and started directly.  If those two calls work, the only thing
   standing between the user and manual targets is the DescribeRegions call.

Usage (inside WSL, from the repo root):
    uv run python scripts/testenv/aws_min_perm_repro.py
    uv run python scripts/testenv/aws_min_perm_repro.py --skip-ops   # list only
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from onoff import targets
from onoff.models import Kind, Resource
from onoff.providers.aws_sdk import AwsSdkProvider
from onoff.storage import StateStore, get_data_dir

REGION = "ap-northeast-1"
CLUSTER = "onoff-test-cluster"
SERVICE = "onoff-test-svc"
INSTANCE_ID = "i-058288051dde6eb0b"
FUNCTION = "onoff-test-fn-1"


def manual_resource(profile: str, account: str, kind: str) -> Resource | None:
    """Mirror onoff.targets._to_resource() for the three AWS kinds."""
    if kind == Kind.ECS_SERVICE:
        return Resource(
            provider="aws",
            account=profile,
            kind=Kind.ECS_SERVICE,
            id=f"arn:aws:ecs:{REGION}:{account}:service/{CLUSTER}/{SERVICE}",
            name=f"{CLUSTER}/{SERVICE}",
            region=REGION,
            status="manual (state not verified)",
            running=None,
            tags={},
            meta={"cluster": CLUSTER, "service": SERVICE},
        )
    if kind == Kind.EC2:
        return Resource(
            provider="aws",
            account=profile,
            kind=Kind.EC2,
            id=INSTANCE_ID,
            name=INSTANCE_ID,
            region=REGION,
            status="manual (state not verified)",
            running=None,
            tags={},
            meta={},
        )
    if kind == Kind.LAMBDA:
        return Resource(
            provider="aws",
            account=profile,
            kind=Kind.LAMBDA,
            id=f"manual:lambda:{REGION}:{FUNCTION}",
            name=FUNCTION,
            region=REGION,
            status="manual (state not verified)",
            running=None,
            tags={},
            meta={},
        )
    return None


def describe_error(exc: Exception) -> str:
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        return f"{err.get('Code')}: {err.get('Message')}"
    return f"{type(exc).__name__}: {exc}"


def probe_listing(provider: AwsSdkProvider, account: str) -> None:
    print("  [1] list_resources() -- the call the GUI makes on account select")
    try:
        resources = provider.list_resources()
    except (ClientError, BotoCoreError) as exc:
        print(f"      RAISED  {describe_error(exc)}")
        print("      -> _on_loaded() never runs, so manual targets are never shown")
    else:
        # Mirror OnOffApp.reload_current(): manual targets are appended to the
        # discovered resources and their state is read one resource at a time.
        # If this stops happening the GUI shows nothing to act on, so assert it.
        present = {r.key for r in resources}
        manual = [r for r in targets.for_account("aws", account) if r.key not in present]
        for extra in manual:
            live = provider.verify(extra) or extra
            resources.append(live)
        print(f"      returned {len(resources)} row(s): "
              f"{len(resources) - len(manual)} discovered + {len(manual)} manual")
        for res in manual:
            print(f"      manual target shown: [{res.kind}] {res.name} ({res.region})")
        for res in resources:
            if res.key in {m.key for m in manual}:
                print(f"        status={res.status!r} running={res.running!r} "
                      f"tags={res.tags!r}")
                print(f"        tag filter would "
                      f"{'keep' if res.meta.get('manual') or res.matches_tag_filter('onoff', 'managed') else 'HIDE'} it")
        if not manual:
            print("      NOTE no manual target in onoff_data/targets.json for this account")
    if provider.last_errors:
        print(f"      warnings: {len(provider.last_errors)}")
        for error in provider.last_errors[:3]:
            print(f"        - {error.splitlines()[0][:150]}")
        if len(provider.last_errors) > 3:
            print(f"        - ... {len(provider.last_errors) - 3} more")
    else:
        print("      warnings: none")


def probe_manual_ops(provider: AwsSdkProvider, resource: Resource) -> None:
    print(f"  [2] manual-target path: stop/start {resource.kind} {resource.name}")
    for action in ("stop", "start"):
        result = getattr(provider, action)(resource)
        state = "ok" if result.ok else "FAILED"
        print(f"      {action:5} {state:6} {result.message}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-ops", action="store_true",
                        help="only run list_resources(), do not stop/start anything")
    args = parser.parse_args()

    path = get_data_dir() / "aws_min_keys.json"
    entries: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))

    kinds = {
        "onoff-min-ecs": Kind.ECS_SERVICE,
        "onoff-min-ec2": Kind.EC2,
        "onoff-min-lambda": Kind.LAMBDA,
    }

    for entry in entries:
        profile = entry["profile"]
        print(f"== {profile} ({entry['user']}) ==")
        provider = AwsSdkProvider(
            profile,
            {
                "access_key_id": entry["access_key_id"],
                "secret_access_key": entry["secret_access_key"],
            },
            StateStore(),
        )
        probe_listing(provider, provider.account)

        if args.skip_ops:
            print()
            continue

        resource = manual_resource(profile, entry["account"], kinds[profile])
        if resource is None:
            raise SystemExit(f"unknown kind for {profile}")
        probe_manual_ops(provider, resource)
        print()


if __name__ == "__main__":
    main()
