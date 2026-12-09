#!/usr/bin/env bash
# Set labels on an App Engine version (gcloud has no flag for this).
# Run inside WSL with gcloud authenticated.
set -euo pipefail

PROJECT=${PROJECT:-okamo1-153103}
SERVICE=${SERVICE:-default}
VERSION=${VERSION:-onoff-test}
LABELS=${LABELS:-'{"onoff":"managed","test":"true"}'}

TOKEN=$(gcloud auth print-access-token)
PAYLOAD="{\"labels\": $LABELS}"
curl -s -X PATCH \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d "$PAYLOAD" \
  "https://appengine.googleapis.com/v1/apps/${PROJECT}/services/${SERVICE}/versions/${VERSION}?updateMask=labels"
echo
