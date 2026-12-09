#!/usr/bin/env bash
# Create dummy AWS resources for onoff testing (EC2 x3, ECS/Fargate service, Lambda x2).
# All resources are tagged onoff=managed,test=true so onoff can find them.
# Run inside WSL:  AWS_PROFILE=okamo bash scripts/testenv/aws_up.sh
set -euo pipefail

PROFILE=${AWS_PROFILE:-okamo}
REGION=${AWS_REGION:-ap-northeast-1}
export AWS_PROFILE=$PROFILE

echo "profile=$PROFILE region=$REGION"

VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --region "$REGION" \
  --query 'Vpcs[0].VpcId' --output text)
SUBNET=$(aws ec2 describe-subnets --filters Name=vpc-id,Values="$VPC" --region "$REGION" \
  --query 'Subnets[0].SubnetId' --output text)
SG=$(aws ec2 describe-security-groups --filters Name=vpc-id,Values="$VPC" Name=group-name,Values=default \
  --region "$REGION" --query 'SecurityGroups[0].GroupId' --output text)
AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
  --region "$REGION" --query 'Parameter.Value' --output text)
echo "vpc=$VPC subnet=$SUBNET sg=$SG ami=$AMI"

# ---- EC2 x3 ----------------------------------------------------------------
echo "== EC2 =="
aws ec2 run-instances --region "$REGION" --image-id "$AMI" --instance-type t3.micro --count 3 \
  --subnet-id "$SUBNET" --security-group-ids "$SG" \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=onoff-test-ec2},{Key=onoff,Value=managed},{Key=test,Value=true}]" \
  --query 'Instances[].InstanceId' --output text

# ---- ECS Fargate -----------------------------------------------------------
echo "== ECS =="
aws ecs create-cluster --region "$REGION" --cluster-name onoff-test-cluster \
  --tags key=onoff,value=managed key=test,value=true >/dev/null || true

cat > /tmp/onoff-task.json <<'JSON'
{
  "family": "onoff-test",
  "networkMode": "awsvpc",
  "requiresCompatibilities": ["FARGATE"],
  "cpu": "256",
  "memory": "512",
  "containerDefinitions": [
    {
      "name": "web",
      "image": "public.ecr.aws/nginx/nginx:latest",
      "essential": true,
      "portMappings": [{"containerPort": 80, "protocol": "tcp"}]
    }
  ]
}
JSON

aws ecs register-task-definition --region "$REGION" --cli-input-json file:///tmp/onoff-task.json >/dev/null

aws ecs create-service --region "$REGION" --cluster onoff-test-cluster \
  --service-name onoff-test-svc --task-definition onoff-test --desired-count 1 \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNET],securityGroups=[$SG],assignPublicIp=ENABLED}" \
  --tags key=onoff,value=managed key=test,value=true >/dev/null || true

aws application-autoscaling register-scalable-target --region "$REGION" \
  --service-namespace ecs \
  --resource-id service/onoff-test-cluster/onoff-test-svc \
  --scalable-dimension ecs:service:DesiredCount \
  --min-capacity 1 --max-capacity 3 >/dev/null

# ---- Lambda x2 -------------------------------------------------------------
echo "== Lambda =="
ROLE_ARN=$(aws iam get-role --role-name onoff-test-lambda-role --query 'Role.Arn' --output text 2>/dev/null || true)
if [ -z "$ROLE_ARN" ]; then
  ROLE_ARN=$(aws iam create-role --role-name onoff-test-lambda-role \
    --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
    --query 'Role.Arn' --output text)
  aws iam attach-role-policy --role-name onoff-test-lambda-role \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  echo "waiting for IAM role propagation ..."
  sleep 15
fi
echo "role=$ROLE_ARN"

mkdir -p /tmp/onoff-lambda
cat > /tmp/onoff-lambda/lambda_function.py <<'PY'
def handler(event, context):
    return {"ok": True}
PY
python3 - <<'PY'
import zipfile
with zipfile.ZipFile("/tmp/onoff-lambda.zip", "w") as z:
    z.write("/tmp/onoff-lambda/lambda_function.py", "lambda_function.py")
PY

for fn in onoff-test-fn-1 onoff-test-fn-2; do
  aws lambda create-function --region "$REGION" --function-name "$fn" \
    --runtime python3.12 --handler lambda_function.handler --role "$ROLE_ARN" \
    --zip-file fileb:///tmp/onoff-lambda.zip \
    --tags onoff=managed,test=true >/dev/null 2>&1 || echo "already exists: $fn"
done

# fn-1 keeps a reserved concurrency so onoff must restore 5 (not "unset").
aws lambda put-function-concurrency --region "$REGION" \
  --function-name onoff-test-fn-1 --reserved-concurrent-executions 5

echo
echo "done. verify with:"
echo "  aws ec2 describe-instances --filters Name=tag:onoff,Values=managed --query 'Reservations[].Instances[].[InstanceId,State.Name]' --output text --region $REGION"
