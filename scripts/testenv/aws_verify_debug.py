"""Debug helper: show why verify() cannot read a manual target.

    PYTHONPATH=src uv run --no-project --python 3.12 --with boto3 \
      python scripts/testenv/aws_verify_debug.py onoff-min-ecs
"""

from __future__ import annotations

import json
import sys

from onoff import targets
from onoff.models import Kind, Resource
from onoff.providers.aws_sdk import AwsSdkProvider
from onoff.storage import StateStore, get_data_dir

profile = sys.argv[1] if len(sys.argv) > 1 else "onoff-min-ecs"
entries = json.loads((get_data_dir() / "aws_min_keys.json").read_text(encoding="utf-8"))
entry = next(e for e in entries if e["profile"] == profile)
provider = AwsSdkProvider(
    profile,
    {"access_key_id": entry["access_key_id"],
     "secret_access_key": entry["secret_access_key"]},
    StateStore(),
)

rows = targets.for_account("aws", profile)
if len(sys.argv) > 2:
    # Build an ad-hoc manual EC2 target, e.g. when listing finds the instance
    # anyway and the target would be de-duplicated.
    built = targets._to_resource(  # noqa: SLF001 - debugging helper
        "aws",
        profile,
        {"kind": "ec2", "instance_id": sys.argv[2],
         "region": "ap-northeast-1", "name": "manual-ec2"},
    )
    rows = [*rows, built] if built is not None else rows
print(f"{len(rows)} manual target(s) for {profile}")
for res in rows:
    print(f"  kind={res.kind} id={res.id} region={res.region}")
    print(f"  meta={res.meta}")
    try:
        if res.kind == Kind.ECS_SERVICE:
            cluster = res.meta.get("cluster") or ""
            service = res.id if ":service/" in res.id else res.name.rsplit("/", 1)[-1]
            ecs = provider._session().client("ecs", region_name=res.region)
            print(f"  describe_services(cluster={cluster!r}, services={[service]!r})")
            print(f"  -> {ecs.describe_services(cluster=cluster, services=[service])}")
        elif res.kind == Kind.EC2:
            ec2 = provider._session().client("ec2", region_name=res.region)
            print(f"  -> {ec2.describe_instances(InstanceIds=[res.id])}")
        elif res.kind == Kind.LAMBDA:
            client = provider._session().client("lambda", region_name=res.region)
            print(f"  -> {client.get_function_concurrency(FunctionName=res.name)}")
    except Exception as exc:  # noqa: BLE001 - debugging
        print(f"  RAISED {type(exc).__name__}: {exc}")
    verified = provider.verify(res)
    print(f"  verify() -> "
          f"{'None' if verified is None else repr(verified.status) + ' running=' + repr(verified.running)}")
    for error in provider.last_errors:
        print(f"  last_errors: {error.splitlines()[0][:200]}")
