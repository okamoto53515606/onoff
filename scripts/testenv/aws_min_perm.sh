#!/usr/bin/env bash
# Create least-privilege IAM users WITHOUT any List permission, to reproduce
# the "ec2:DescribeRegions is required even for manual targets" bug.
#
# Three users (one per resource type, so each policy stays tiny):
#   onoff-min-ecs     ecs:UpdateService / DescribeServices on one service
#                     + application-autoscaling (same as the reported policy)
#   onoff-min-ec2     ec2:DescribeInstances / Stop / Start on one instance
#   onoff-min-lambda  lambda:Get/Put/DeleteFunctionConcurrency on one function
#
# None of them can list anything: no ecs:List*, no lambda:ListFunctions,
# no ec2:DescribeRegions.
#
# Keys are written to onoff_data/aws_min_keys.json; secrets are never printed.
#
# Run inside WSL:
#   AWS_PROFILE=okamo bash scripts/testenv/aws_min_perm.sh
#
# Override the target resources with env vars if needed:
#   ECS_CLUSTER / ECS_SERVICE / EC2_INSTANCE_ID / LAMBDA_FUNCTION / REGION
set -euo pipefail

export AWS_PROFILE=${AWS_PROFILE:-okamo}
REGION=${REGION:-ap-northeast-1}
ECS_CLUSTER=${ECS_CLUSTER:-onoff-test-cluster}
ECS_SERVICE=${ECS_SERVICE:-onoff-test-svc}
EC2_INSTANCE_ID=${EC2_INSTANCE_ID:-i-058288051dde6eb0b}
LAMBDA_FUNCTION=${LAMBDA_FUNCTION:-onoff-test-fn-1}
OUT=${OUT:-/mnt/d/work/onoff/onoff_data/aws_min_keys.json}
export OUT

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
echo "account=$ACCOUNT region=$REGION"
echo "ecs=$ECS_CLUSTER/$ECS_SERVICE ec2=$EC2_INSTANCE_ID lambda=$LAMBDA_FUNCTION"

ECS_ARN="arn:aws:ecs:${REGION}:${ACCOUNT}:service/${ECS_CLUSTER}/${ECS_SERVICE}"
EC2_ARN="arn:aws:ec2:${REGION}:${ACCOUNT}:instance/${EC2_INSTANCE_ID}"
LAMBDA_ARN="arn:aws:lambda:${REGION}:${ACCOUNT}:function:${LAMBDA_FUNCTION}"

ensure_user() {
  aws iam create-user --user-name "$1" >/dev/null 2>&1 || echo "user exists: $1"
}

put_policy() {
  local user=$1 doc=$2
  aws iam put-user-policy --user-name "$user" \
    --policy-name onoff-min-policy --policy-document "$doc"
}

# ---- ECS: exactly the reported policy (no List calls, no sts) --------------
ensure_user onoff-min-ecs
put_policy onoff-min-ecs "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [
    {
      \"Effect\": \"Allow\",
      \"Action\": [\"ecs:UpdateService\", \"ecs:DescribeServices\"],
      \"Resource\": \"${ECS_ARN}\"
    },
    {
      \"Effect\": \"Allow\",
      \"Action\": [
        \"application-autoscaling:RegisterScalableTarget\",
        \"application-autoscaling:DescribeScalableTargets\",
        \"application-autoscaling:DescribeScalingPolicies\"
      ],
      \"Resource\": \"*\"
    }
  ]
}"
echo "policy attached: onoff-min-ecs"

# ---- EC2: stop/start one instance, no DescribeRegions ---------------------
ensure_user onoff-min-ec2
put_policy onoff-min-ec2 "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [
    {
      \"Effect\": \"Allow\",
      \"Action\": [\"ec2:DescribeInstances\"],
      \"Resource\": \"*\"
    },
    {
      \"Effect\": \"Allow\",
      \"Action\": [\"ec2:StopInstances\", \"ec2:StartInstances\"],
      \"Resource\": \"${EC2_ARN}\"
    }
  ]
}"
echo "policy attached: onoff-min-ec2"

# ---- Lambda: pause/resume one function, no ListFunctions ------------------
ensure_user onoff-min-lambda
put_policy onoff-min-lambda "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [
    {
      \"Effect\": \"Allow\",
      \"Action\": [
        \"lambda:GetFunctionConcurrency\",
        \"lambda:PutFunctionConcurrency\",
        \"lambda:DeleteFunctionConcurrency\"
      ],
      \"Resource\": \"${LAMBDA_ARN}\"
    }
  ]
}"
echo "policy attached: onoff-min-lambda"

if [ -f "$OUT" ]; then
  echo "access keys already exist: $OUT (left untouched)"
  exit 0
fi

mkdir -p "$(dirname "$OUT")"
KEYS=()
for user in onoff-min-ecs onoff-min-ec2 onoff-min-lambda; do
  aws iam create-access-key --user-name "$user" --output json > "/tmp/${user}-key.json"
  KEYS+=("/tmp/${user}-key.json")
done

python3 - "$OUT" "$ACCOUNT" "${KEYS[@]}" <<'PY'
import json, os, sys

out, account, paths = sys.argv[1], sys.argv[2], sys.argv[3:]
entries = []
for path in paths:
    data = json.load(open(path))["AccessKey"]
    entries.append({
        "profile": data["UserName"],
        "user": data["UserName"],
        "account": account,
        "access_key_id": data["AccessKeyId"],
        "secret_access_key": data["SecretAccessKey"],
    })
with open(out, "w", encoding="utf-8") as f:
    json.dump(entries, f, indent=2)
os.chmod(out, 0o600)
print("written:", out)
for e in entries:
    print(" ", e["profile"], e["access_key_id"])
PY

echo
echo "note: IAM changes can take a few seconds to propagate before the repro"
