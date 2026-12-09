"""Restore the ECS test service autoscaling target (min 1 / max 3, desired 1)."""

from __future__ import annotations

import json

import boto3

from onoff.storage import get_data_dir

CLUSTER = "onoff-test-cluster"
SERVICE = "onoff-test-svc"
REGION = "ap-northeast-1"
RESOURCE_ID = f"service/{CLUSTER}/{SERVICE}"


def main() -> None:
    keys = json.loads((get_data_dir() / "aws_test_keys.json").read_text(encoding="utf-8"))
    key = keys[0]
    session = boto3.Session(
        aws_access_key_id=key["access_key_id"],
        aws_secret_access_key=key["secret_access_key"],
    )
    aas = session.client("application-autoscaling", region_name=REGION)
    ecs = session.client("ecs", region_name=REGION)

    aas.register_scalable_target(
        ServiceNamespace="ecs",
        ResourceId=RESOURCE_ID,
        ScalableDimension="ecs:service:DesiredCount",
        MinCapacity=1,
        MaxCapacity=3,
    )
    ecs.update_service(cluster=CLUSTER, service=SERVICE, desiredCount=1)
    target = aas.describe_scalable_targets(
        ServiceNamespace="ecs",
        ResourceIds=[RESOURCE_ID],
        ScalableDimension="ecs:service:DesiredCount",
    )["ScalableTargets"][0]
    print("min/max:", target["MinCapacity"], target["MaxCapacity"])


if __name__ == "__main__":
    main()
