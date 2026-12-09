#!/usr/bin/env bash
# Create the service account used by the portable GCP backend and grant roles.
# Run inside WSL:  bash scripts/testenv/gcp_sa_setup.sh
set -euo pipefail

PROJECT=${PROJECT:-okamo1-153103}
SA=onoff-test-sa@${PROJECT}.iam.gserviceaccount.com
KEY=${KEY:-/mnt/d/work/onoff/onoff_data/sa.json}

gcloud iam service-accounts create onoff-test-sa \
  --display-name="onoff test" --project "$PROJECT" 2>/dev/null || true

for role in \
  roles/viewer \
  roles/compute.instanceAdmin.v1 \
  roles/run.admin \
  roles/appengine.appAdmin \
  roles/container.admin
do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:$SA" --role="$role" --quiet >/dev/null
  echo "granted $role"
done

gcloud iam service-accounts keys create "$KEY" --iam-account="$SA" --project "$PROJECT" --quiet
echo "key written to $KEY"

# Cloud Run updates validate the runtime service account, so the caller needs actAs.
COMPUTE_SA=$(gcloud compute project-info describe --project "$PROJECT" \
  --format="value(defaultServiceAccount)" 2>/dev/null || true)
if [ -n "$COMPUTE_SA" ]; then
  gcloud iam service-accounts add-iam-policy-binding "$COMPUTE_SA" \
    --member="serviceAccount:$SA" --role=roles/iam.serviceAccountUser --quiet >/dev/null
  echo "granted actAs on $COMPUTE_SA"
fi
