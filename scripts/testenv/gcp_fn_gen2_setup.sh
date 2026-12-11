#!/usr/bin/env bash
# Create the GCP test resource for the Cloud Run Function (2nd gen) case:
# a gen2 HTTP function that runs as its OWN service account, behind an
# external HTTP load balancer, labelled onoff=managed.
#
# This mirrors the customer setup where stopping the function failed with
# "Permission 'iam.serviceAccounts.actAs' denied" and then with a 409 about
# an existing revision.
#
# Run inside WSL:
#   PROJECT=okamo1-153103 bash scripts/testenv/gcp_fn_gen2_setup.sh
#
# Idempotent: existing resources are reused.
set -euo pipefail

PROJECT=${PROJECT:-okamo1-153103}
REGION=${REGION:-asia-northeast1}
FN=${FN:-onoff-fn-gen2}
RUNTIME_SA=${RUNTIME_SA:-onoff-fn-runtime@${PROJECT}.iam.gserviceaccount.com}
SRC=${SRC:-/tmp/${FN}-src}

echo "project=$PROJECT region=$REGION function=$FN runtime_sa=$RUNTIME_SA"

gcloud services enable cloudfunctions.googleapis.com run.googleapis.com \
  compute.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com eventarc.googleapis.com \
  --project "$PROJECT" --quiet

# ---- runtime service account (deliberately NOT the default compute SA) ----
gcloud iam service-accounts create "${RUNTIME_SA%%@*}" \
  --display-name="onoff fn runtime" --project "$PROJECT" 2>/dev/null \
  || echo "runtime service account exists"

# ---- source ----------------------------------------------------------------
mkdir -p "$SRC"
cat > "$SRC/main.py" <<'PY'
def hello(request):
    return "ok", 200
PY
cat > "$SRC/requirements.txt" <<'REQ'
functions-framework==3.8.0
REQ

# ---- 2nd gen function ------------------------------------------------------
# --service-account forces a custom runtime account, which is what makes
# Cloud Run demand iam.serviceAccounts.actAs on every update.
# --ingress-settings=internal-and-gclb is the setting the customer uses so
# only the load balancer can reach it.
if gcloud functions describe "$FN" --gen2 --region="$REGION" \
      --project "$PROJECT" >/dev/null 2>&1; then
  echo "function exists; updating labels and service account"
  gcloud functions deploy "$FN" --gen2 --region="$REGION" --project "$PROJECT" \
    --source "$SRC" --runtime=python312 --entry-point=hello \
    --trigger-http --allow-unauthenticated \
    --service-account="$RUNTIME_SA" \
    --ingress-settings=internal-and-gclb \
    --update-labels=onoff=managed --quiet
else
  gcloud functions deploy "$FN" --gen2 --region="$REGION" --project "$PROJECT" \
    --source "$SRC" --runtime=python312 --entry-point=hello \
    --trigger-http --allow-unauthenticated \
    --service-account="$RUNTIME_SA" \
    --ingress-settings=internal-and-gclb \
    --update-labels=onoff=managed --quiet
fi

# ---- external HTTP load balancer in front of the function ------------------
ADDR=${FN}-ip
NEG=${FN}-neg
BACKEND=${FN}-backend
URLMAP=${FN}-urlmap
PROXY=${FN}-proxy
RULE=${FN}-rule

gcloud compute addresses describe "$ADDR" --global --project "$PROJECT" >/dev/null 2>&1 \
  || gcloud compute addresses create "$ADDR" --global --project "$PROJECT" --quiet

# A serverless NEG for a 2nd gen function points at the backing Cloud Run
# service, which carries the same name as the function.
gcloud compute network-endpoint-groups describe "$NEG" --region="$REGION" \
    --project "$PROJECT" >/dev/null 2>&1 \
  || gcloud compute network-endpoint-groups create "$NEG" --region="$REGION" \
       --project "$PROJECT" --network-endpoint-type=serverless \
       --cloud-run-service="$FN" --quiet

gcloud compute backend-services describe "$BACKEND" --global \
    --project "$PROJECT" >/dev/null 2>&1 \
  || gcloud compute backend-services create "$BACKEND" --global \
       --project "$PROJECT" --quiet

if ! gcloud compute backend-services describe "$BACKEND" --global \
       --project "$PROJECT" --format="value(backends[].group)" | grep -q "$NEG"; then
  gcloud compute backend-services add-backend "$BACKEND" --global \
    --project "$PROJECT" --network-endpoint-group="$NEG" \
    --network-endpoint-group-region="$REGION" --quiet
fi

gcloud compute url-maps describe "$URLMAP" --global --project "$PROJECT" >/dev/null 2>&1 \
  || gcloud compute url-maps create "$URLMAP" --project "$PROJECT" \
       --default-service="$BACKEND" --quiet

gcloud compute target-http-proxies describe "$PROXY" --project "$PROJECT" >/dev/null 2>&1 \
  || gcloud compute target-http-proxies create "$PROXY" --project "$PROJECT" \
       --url-map="$URLMAP" --quiet

gcloud compute forwarding-rules describe "$RULE" --global --project "$PROJECT" >/dev/null 2>&1 \
  || gcloud compute forwarding-rules create "$RULE" --global --project "$PROJECT" \
       --target-http-proxy="$PROXY" --address="$ADDR" --ports=80 --quiet

IP=$(gcloud compute addresses describe "$ADDR" --global --project "$PROJECT" \
  --format="value(address)")
echo
echo "load balancer URL: http://${IP}/"
echo "function URL:      $(gcloud functions describe "$FN" --gen2 --region="$REGION" \
  --project "$PROJECT" --format="value(serviceConfig.uri)")"
echo "runtime SA:        $(gcloud functions describe "$FN" --gen2 --region="$REGION" \
  --project "$PROJECT" --format="value(serviceConfig.serviceAccountEmail)")"
echo "ingress:           $(gcloud run services describe "$FN" --region="$REGION" \
  --project "$PROJECT" --format="value(metadata.annotations.'run.googleapis.com/ingress')")"
