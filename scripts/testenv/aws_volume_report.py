"""Report the EBS volumes attached to the tagged test instances (what still costs money when stopped)."""

from __future__ import annotations

import json

import boto3

from onoff.storage import get_data_dir

REGION = "ap-northeast-1"


def main() -> None:
    keys = json.loads((get_data_dir() / "aws_test_keys.json").read_text(encoding="utf-8"))
    key = keys[0]
    session = boto3.Session(
        aws_access_key_id=key["access_key_id"],
        aws_secret_access_key=key["secret_access_key"],
    )
    ec2 = session.client("ec2", region_name=REGION)
    reservations = ec2.describe_instances(
        Filters=[{"Name": "tag:onoff", "Values": ["managed"]}]
    )["Reservations"]
    volume_ids = []
    for reservation in reservations:
        for inst in reservation["Instances"]:
            for mapping in inst.get("BlockDeviceMappings", []):
                volume_ids.append(mapping["Ebs"]["VolumeId"])
    if not volume_ids:
        print("no volumes")
        return
    volumes = ec2.describe_volumes(VolumeIds=volume_ids)["Volumes"]
    total_gb = 0
    for volume in volumes:
        total_gb += volume["Size"]
        print(f"{volume['VolumeId']} {volume['Size']}GB {volume['VolumeType']} {volume['State']}")
    print(f"total: {total_gb} GB")


if __name__ == "__main__":
    main()
