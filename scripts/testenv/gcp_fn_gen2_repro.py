"""Reproduce the Cloud Functions (2nd gen) behind a load balancer case.

The function is served by a Cloud Run service, so onoff sees it as
Kind.CLOUD_RUN and stops it by patching ``ingress``.  Two failures have been
reported for that path:

1. ``Permission 'iam.serviceAccounts.actAs' denied`` -- Cloud Run validates the
   service's runtime service account on every update, so the onoff service
   account needs roles/iam.serviceAccountUser on it.
2. ``409 Revision named ... with different configuration already exists``.

Usage (inside WSL, from the repo root):

    PROJECT=okamo1-153103 FN=onoff-fn-gen2 \
      PYTHONPATH=src uv run --no-project --python 3.12 --with requests \
      --with google-auth python scripts/testenv/gcp_fn_gen2_repro.py

    --skip-ops   only list, do not stop/start
    --only-stop  stop the function and leave it stopped
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from onoff.models import Kind, Resource
from onoff.providers.gcp_sdk import GcpSdkProvider
from onoff.storage import StateStore, get_data_dir

PROJECT = os.environ.get("PROJECT", "okamo1-153103")
FUNCTION = os.environ.get("FN", "onoff-fn-gen2")
REGION = os.environ.get("REGION", "asia-northeast1")


def provider() -> GcpSdkProvider:
    path = get_data_dir() / "sa.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    print(f"service account: {info.get('client_email')}")
    return GcpSdkProvider(PROJECT, info, StateStore())


def find_cloud_run(resources: list[Resource]) -> Resource | None:
    for res in resources:
        if res.kind == Kind.CLOUD_RUN and res.name == FUNCTION:
            return res
    return None


def show(label: str, res: Resource) -> None:
    print(f"  {label}: status={res.status!r} running={res.running} "
          f"region={res.region}")
    print(f"    ingress={res.meta.get('ingress')!r} "
          f"managed_by={res.meta.get('managed_by')!r}")
    print(f"    labels={res.tags}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-ops", action="store_true")
    parser.add_argument("--only-stop", action="store_true")
    args = parser.parse_args()

    ok, message = provider().check_auth()
    print(f"check_auth: {ok} {message}")

    p = provider()
    resources = p.list_resources()
    cloud_run = [r for r in resources if r.kind == Kind.CLOUD_RUN]
    print(f"[1] list_resources(): {len(resources)} resource(s), "
          f"{len(cloud_run)} Cloud Run service(s)")
    for res in cloud_run:
        show(res.name, res)
    if p.last_errors:
        for error in p.last_errors:
            print(f"    warning: {error.splitlines()[0][:160]}")

    target = find_cloud_run(resources)
    if target is None:
        print(f"!! {FUNCTION} not found in the listing")
        return 2

    print()
    print(f"tag filter (require_tag={True}, onoff=managed) would "
          f"{'keep' if target.tags.get('onoff') == 'managed' else 'HIDE'} this row")

    if args.skip_ops:
        return 0

    print()
    print(f"[2] stop({target.name})")
    result = p.stop(target)
    print(f"    ok={result.ok} message={result.message}")

    if args.only_stop:
        return 0 if result.ok else 1

    if result.ok:
        print()
        print(f"[3] start({target.name})")
        result = p.start(target)
        print(f"    ok={result.ok} message={result.message}")

    print()
    print("[4] state after the round trip")
    after = p.list_resources()
    latest = find_cloud_run(after)
    if latest is not None:
        show(latest.name, latest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
