"""Round-trip the Lambda pause/restore logic and leave the functions in the original state."""

from __future__ import annotations

import json

import boto3
from botocore.exceptions import ClientError

from onoff.providers.aws_sdk import AwsSdkProvider
from onoff.storage import StateStore, get_data_dir

REGION = "ap-northeast-1"
FN1 = "onoff-test-fn-1"
FN2 = "onoff-test-fn-2"


def main() -> None:
    keys = json.loads((get_data_dir() / "aws_test_keys.json").read_text(encoding="utf-8"))
    key = keys[0]
    credentials = {
        "access_key_id": key["access_key_id"],
        "secret_access_key": key["secret_access_key"],
    }
    session = boto3.Session(
        aws_access_key_id=credentials["access_key_id"],
        aws_secret_access_key=credentials["secret_access_key"],
    )
    lam = session.client("lambda", region_name=REGION)

    # Original state: fn-1 = 5, fn-2 = unset.
    lam.put_function_concurrency(FunctionName=FN1, ReservedConcurrentExecutions=5)
    try:
        lam.delete_function_concurrency(FunctionName=FN2)
    except ClientError:
        pass

    provider = AwsSdkProvider("onoff-test-1", credentials, StateStore())
    resources = [r for r in provider.list_resources() if r.name in (FN1, FN2)]

    for res in resources:
        print(f"stop  {res.name}: {provider.stop(res)}")
    for res in resources:
        print(f"start {res.name}: {provider.start(res)}")

    for name in (FN1, FN2):
        try:
            value = lam.get_function_concurrency(FunctionName=name).get(
                "ReservedConcurrentExecutions"
            )
            print(f"result {name} reserved={value if value is not None else 'unset'}")
        except ClientError:
            print(f"result {name} reserved=unset")


if __name__ == "__main__":
    main()
