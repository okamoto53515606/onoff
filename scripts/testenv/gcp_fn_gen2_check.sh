#!/usr/bin/env bash
# Reachability check for the gen2 function test resource.
#
#   bash scripts/testenv/gcp_fn_gen2_check.sh [LB_IP]
#
# Prints the HTTP status for (1) the load balancer and (2) the function URL
# directly, plus the two ingress views that matter:
#   * Cloud Functions  serviceConfig.ingressSettings  (ALLOW_*)
#   * Cloud Run        run.googleapis.com/ingress     (INGRESS_TRAFFIC_*)
set -uo pipefail

PROJECT=${PROJECT:-okamo1-153103}
REGION=${REGION:-asia-northeast1}
FN=${FN:-onoff-fn-gen2}

IP=${1:-$(gcloud compute addresses describe "${FN}-ip" --global \
  --project "$PROJECT" --format="value(address)")}
FURL=$(gcloud functions describe "$FN" --gen2 --region="$REGION" \
  --project "$PROJECT" --format="value(serviceConfig.uri)")

echo "lb      : http://${IP}/"
echo "function: ${FURL}"
echo "lb  http: $(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "http://${IP}/")"
echo "fn  http: $(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "${FURL}")"
echo "fn ingressSettings: $(gcloud functions describe "$FN" --gen2 --region="$REGION" \
  --project "$PROJECT" --format="value(serviceConfig.ingressSettings)")"
echo "run ingress       : $(gcloud run services describe "$FN" --region="$REGION" \
  --project "$PROJECT" --format="value(metadata.annotations.'run.googleapis.com/ingress')")"
echo "revision          : $(gcloud functions describe "$FN" --gen2 --region="$REGION" \
  --project "$PROJECT" --format="value(serviceConfig.revision)")"
echo "label onoff       : $(gcloud functions describe "$FN" --gen2 --region="$REGION" \
  --project "$PROJECT" --format="value(labels.onoff)")"
