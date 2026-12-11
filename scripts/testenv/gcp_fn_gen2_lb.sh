#!/usr/bin/env bash
# Turn the test load balancer off (stop its hourly charge) without touching the
# function, or bring it back.
#
#   bash scripts/testenv/gcp_fn_gen2_lb.sh off   # stop paying for the LB
#   bash scripts/testenv/gcp_fn_gen2_lb.sh on    # recreate it
#
# A global external Application Load Balancer is billed per forwarding rule per
# hour, and a reserved address that is not in use is billed as well.  Both are
# removed by "off".  The url map, target proxy, backend service and serverless
# NEG are free while they have no forwarding rule, so they are kept and "on"
# only has to recreate the address and the rule.
set -uo pipefail

PROJECT=${PROJECT:-okamo1-153103}
REGION=${REGION:-asia-northeast1}
FN=${FN:-onoff-fn-gen2}
ADDR=${FN}-ip
RULE=${FN}-rule
PROXY=${FN}-proxy
IP_FILE=${IP_FILE:-/tmp/${FN}-ip.txt}

ACTION=${1:-}
case "$ACTION" in
  off)
    gcloud compute forwarding-rules delete "$RULE" --global --project "$PROJECT" --quiet
    gcloud compute addresses delete "$ADDR" --global --project "$PROJECT" --quiet
    echo "forwarding rule and address deleted -- no LB charges from now on"
    echo "note: the load balancer URL changes when it is recreated"
    ;;
  on)
    gcloud compute addresses describe "$ADDR" --global --project "$PROJECT" >/dev/null 2>&1 \
      || gcloud compute addresses create "$ADDR" --global --project "$PROJECT" --quiet
    gcloud compute forwarding-rules describe "$RULE" --global --project "$PROJECT" >/dev/null 2>&1 \
      || gcloud compute forwarding-rules create "$RULE" --global --project "$PROJECT" \
           --target-http-proxy="$PROXY" --address="$ADDR" --ports=80 --quiet
    gcloud compute addresses describe "$ADDR" --global --project "$PROJECT" \
      --format="value(address)" > "$IP_FILE"
    echo "load balancer URL: http://$(cat "$IP_FILE")/"
    echo "(a fresh address takes a minute or two before it answers)"
    ;;
  *)
    echo "usage: $0 off|on" >&2
    exit 2
    ;;
esac
