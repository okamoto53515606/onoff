#!/usr/bin/env bash
# Find which request shape lets us change the ingress of a Cloud Functions
# (2nd gen) function's backing Cloud Run service without the
# "Revision named ... with different configuration already exists" 409.
#
#   bash scripts/testenv/gcp_fn_gen2_probe.sh
#
# Uses your own gcloud credentials; the provider test uses the onoff SA.
set -uo pipefail

PROJECT=${PROJECT:-okamo1-153103}
REGION=${REGION:-asia-northeast1}
FN=${FN:-onoff-fn-gen2}

TOKEN=$(gcloud auth print-access-token)
API="https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/services/${FN}"

call() {
  local label=$1 method=$2 url=$3 mask=$4 body=$5
  local out code
  out=$(curl -s -w '\n%{http_code}' -X "$method" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    ${mask:+--data "{\"updateMask\":\"${mask}\",\"validateOnly\":true}"} \
    -d "$body" "$url")
  code=$(echo "$out" | tail -1)
  echo "== ${label}: HTTP ${code}"
  echo "$out" | head -c 400 | sed 's/^/   /'
  echo
}

echo "current ingress: $(gcloud run services describe "$FN" --region="$REGION" \
  --project="$PROJECT" --format="value(metadata.annotations.'run.googleapis.com/ingress')")"

echo
echo "=== A. PATCH {ingress} with updateMask=ingress (what onoff sends) ==="
call "A" PATCH "${API}?updateMask=ingress" "" '{"ingress":"INGRESS_TRAFFIC_INTERNAL_ONLY"}'

echo
echo "=== B. PATCH full service body (read-modify-write) ==="
FULL=$(curl -s -H "Authorization: Bearer ${TOKEN}" "$API")
BODY=$(echo "$FULL" | python3 -c 'import json,sys; d=json.load(sys.stdin); d["ingress"]="INGRESS_TRAFFIC_INTERNAL_ONLY"; print(json.dumps(d))')
call "B" PATCH "${API}?updateMask=ingress" "" "$BODY"

echo
echo "=== C. PATCH {name,ingress} with updateMask=ingress ==="
call "C" PATCH "${API}?updateMask=ingress" "" \
  "{\"name\":\"projects/${PROJECT}/locations/${REGION}/services/${FN}\",\"ingress\":\"INGRESS_TRAFFIC_INTERNAL_ONLY\"}"

echo
echo "=== D. Cloud Functions API: serviceConfig.ingressSettings ==="
FAPI="https://cloudfunctions.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/functions/${FN}"
call "D" PATCH "${FAPI}?updateMask=serviceConfig.ingressSettings" "" \
  '{"serviceConfig":{"ingressSettings":"ALLOW_INTERNAL_ONLY"}}'
