#!/usr/bin/env bash
# Delete every dummy AWS resource created by aws_up.sh.
# Run inside WSL:  AWS_PROFILE=okamo bash scripts/testenv/aws_down.sh
set -uo pipefail

PROFILE=${AWS_PROFILE:-okamo}
REGION=${AWS_REGION:-ap-northeast-1}
export AWS_PROFILE=$PROFILE

echo "profile=$PROFILE region=$REGION"

# ---- Lambda ----------------------------------------------------------------
for fn in onoff-test-fn-1 onoff-test-fn-2; do
  aws lambda delete-function --region "$REGION" --function-name "$fn" 2>/dev/null && echo "deleted lambda $fn"
done
aws iam detach-role-policy --role-name onoff-test-lambda-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null
aws iam delete-role --role-name onoff-test-lambda-role 2>/dev/null && echo "deleted role"

# ---- ECS -------------------------------------------------------------------
aws application-autoscaling deregister-scalable-target --region "$REGION" \
  --service-namespace ecs --resource-id service/onoff-test-cluster/onoff-test-svc \
  --scalable-dimension ecs:service:DesiredCount 2>/dev/null
aws ecs update-service --region "$REGION" --cluster onoff-test-cluster \
  --service onoff-test-svc --desired-count 0 >/dev/null 2>&1
aws ecs delete-service --region "$REGION" --cluster onoff-test-cluster \
  --service onoff-test-svc --force 2>/dev/null && echo "deleted service"
aws ecs deregister-task-definition --region "$REGION" --task-definition onoff-test 2>/dev/null >/dev/null
aws ecs delete-cluster --region "$REGION" --cluster onoff-test-cluster 2>/dev/null && echo "deleted cluster"

# ---- EC2 -------------------------------------------------------------------
IDS=$(aws ec2 describe-instances --region "$REGION" \
  --filters Name=tag:onoff,Values=managed Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[].Instances[].InstanceId' --output text 2>/dev/null)
if [ -n "${IDS:-}" ]; then
  aws ec2 terminate-instances --region "$REGION" --instance-ids $IDS --query 'TerminatingInstances[].InstanceId' --output text
  echo "terminating: $IDS"
else
  echo "no tagged EC2 instances"
fi

echo "done."
