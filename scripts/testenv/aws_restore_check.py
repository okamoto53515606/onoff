"""Check the AWS test environment after a start: ECS counts and Lambda concurrency."""

from __future__ import annotations

import json

import boto3
from botocore.exceptions import ClientError

from onoff.storage import get_data_dir

REGION = "ap-northeast-1"
CLUSTER = "onoff-test-cluster"
SERVICE = "onoff-test-svc"
RESOURCE_ID = f"service/{CLUSTER}/{SERVICE}"


def main() -> None:
    keys = json.loads((get_data_dir() / "aws_test_keys.json").read_text(encoding="utf-8"))
    key = keys[0]
    session = boto3.Session(
        aws_access_key_id=key["access_key_id"],
        aws_secret_access_key=key["secret_access_key"],
    )
    ecs = session.client("ecs", region_name=REGION)
    aas = session.client("application-autoscaling", region_name=REGION)
    lam = session.client("lambda", region_name=REGION)

    svc = ecs.describe_services(cluster=CLUSTER, services=[SERVICE])["services"][0]
    print(f"ecs desired={svc['desiredCount']} running={svc['runningCount']} "
          f"pending={svc['pendingCount']}")

    target = aas.describe_scalable_targets(
        ServiceNamespace="ecs",
        ResourceIds=[RESOURCE_ID],
        ScalableDimension="ecs:service:DesiredCount",
    )["ScalableTargets"][0]
    print(f"ecs autoscaling min={target['MinCapacity']} max={target['MaxCapacity']}")

    for name in ("onoff-test-fn-1", "onoff-test-fn-2"):
        try:
            value = lam.get_function_concurrency(FunctionName=name).get(
                "ReservedConcurrentExecutions"
            )
            print(f"lambda {name} reserved={value if value is not None else 'unset'}")
        except ClientError:
            print(f"lambda {name} reserved=unset")


if __name__ == "__main__":
    main()
