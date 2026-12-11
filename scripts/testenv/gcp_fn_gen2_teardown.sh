#!/usr/bin/env bash
# Delete everything gcp_fn_gen2_setup.sh created.
#
#   bash scripts/testenv/gcp_fn_gen2_teardown.sh
#
# The forwarding rule, address and function are the parts that cost money;
# deleting them is enough to stop billing.
set -uo pipefail

PROJECT=${PROJECT:-okamo1-153103}
REGION=${REGION:-asia-northeast1}
FN=${FN:-onoff-fn-gen2}
RUNTIME_SA=${RUNTIME_SA:-onoff-fn-runtime@${PROJECT}.iam.gserviceaccount.com}

echo "project=$PROJECT region=$REGION function=$FN"

gcloud compute forwarding-rules delete "${FN}-rule" --global --project "$PROJECT" --quiet
gcloud compute target-http-proxies delete "${FN}-proxy" --project "$PROJECT" --quiet
gcloud compute url-maps delete "${FN}-urlmap" --project "$PROJECT" --quiet
gcloud compute backend-services delete "${FN}-backend" --global --project "$PROJECT" --quiet
gcloud compute network-endpoint-groups delete "${FN}-neg" --region="$REGION" \
  --project "$PROJECT" --quiet
gcloud compute addresses delete "${FN}-ip" --global --project "$PROJECT" --quiet
gcloud functions delete "$FN" --gen2 --region="$REGION" --project "$PROJECT" --quiet
gcloud iam service-accounts delete "$RUNTIME_SA" --project "$PROJECT" --quiet

echo "done"
