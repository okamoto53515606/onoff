#!/usr/bin/env bash
# Create the App Engine application (irreversible, region is permanent) and deploy
# one version called onoff-test.  Run inside WSL:
#   bash scripts/testenv/gae_up.sh
set -euo pipefail

PROJECT=${PROJECT:-okamo1-153103}
REGION=${REGION:-asia-northeast1}
export CLOUDSDK_CORE_PROJECT=$PROJECT

if ! gcloud app describe >/dev/null 2>&1; then
  echo "creating App Engine app in $REGION (this cannot be undone) ..."
  gcloud app create --region="$REGION" --quiet
fi

cd "$(dirname "$0")/gae"
gcloud app deploy app.yaml --version=onoff-test --quiet
echo "deployed. list versions with: gcloud app versions list"
