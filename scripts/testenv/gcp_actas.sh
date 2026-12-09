#!/usr/bin/env bash
# Allow the test service account to act as the default compute service account
# (required for Cloud Run service updates).
set -euo pipefail

PROJECT=${PROJECT:-okamo1-153103}
SA=onoff-test-sa@${PROJECT}.iam.gserviceaccount.com

COMPUTE_SA=$(gcloud compute project-info describe --project "$PROJECT" \
  --format="value(defaultServiceAccount)")
echo "compute service account: $COMPUTE_SA"
gcloud iam service-accounts add-iam-policy-binding "$COMPUTE_SA" \
  --member="serviceAccount:$SA" --role=roles/iam.serviceAccountUser --quiet >/dev/null
echo "granted roles/iam.serviceAccountUser on $COMPUTE_SA"
