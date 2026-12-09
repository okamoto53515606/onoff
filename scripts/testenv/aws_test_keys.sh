#!/usr/bin/env bash
# Create a dedicated IAM user for onoff tests with a least-privilege policy and
# two access keys (IAM allows at most two per user).
# Keys are written to onoff_data/aws_test_keys.json; secrets are never printed.
# Run inside WSL:  AWS_PROFILE=okamo bash scripts/testenv/aws_test_keys.sh
set -euo pipefail

USER_NAME=${USER_NAME:-onoff-test}
OUT=${OUT:-/mnt/d/work/onoff/onoff_data/aws_test_keys.json}
export OUT
export AWS_PROFILE=${AWS_PROFILE:-okamo}

aws iam create-user --user-name "$USER_NAME" >/dev/null 2>&1 || echo "user exists: $USER_NAME"

cat > /tmp/onoff-policy.json <<'JSON'
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeInstances",
        "ec2:DescribeRegions",
        "ec2:StopInstances",
        "ec2:StartInstances",
        "ecs:ListClusters",
        "ecs:DescribeClusters",
        "ecs:ListServices",
        "ecs:DescribeServices",
        "ecs:UpdateService",
        "lambda:ListFunctions",
        "lambda:GetFunctionConcurrency",
        "lambda:PutFunctionConcurrency",
        "lambda:DeleteFunctionConcurrency",
        "application-autoscaling:DescribeScalableTargets",
        "application-autoscaling:RegisterScalableTarget",
        "tag:GetResources",
        "resourcegroupstaggingapi:GetResources",
        "sts:GetCallerIdentity"
      ],
      "Resource": "*"
    }
  ]
}
JSON

aws iam put-user-policy --user-name "$USER_NAME" \
  --policy-name onoff-test-policy --policy-document file:///tmp/onoff-policy.json
echo "policy attached"

if [ -f "$OUT" ]; then
  echo "access keys already exist: $OUT (keys left untouched)"
  exit 0
fi

aws iam create-access-key --user-name "$USER_NAME" --output json > /tmp/onoff-key1.json
aws iam create-access-key --user-name "$USER_NAME" --output json > /tmp/onoff-key2.json

python3 - <<'PY'
import json, os

out = os.environ.get("OUT", "/mnt/d/work/onoff/onoff_data/aws_test_keys.json")
keys = []
for index, path in enumerate(("/tmp/onoff-key1.json", "/tmp/onoff-key2.json"), start=1):
    data = json.load(open(path))["AccessKey"]
    keys.append({
        "profile": f"onoff-test-{index}",
        "user": "onoff-test",
        "access_key_id": data["AccessKeyId"],
        "secret_access_key": data["SecretAccessKey"],
    })
with open(out, "w", encoding="utf-8") as f:
    json.dump(keys, f, indent=2)
os.chmod(out, 0o600)
print("written:", out)
print("profiles:", [k["profile"] for k in keys])
print("access key ids:", [k["access_key_id"] for k in keys])
PY
