#!/usr/bin/env bash
# Delete the whole Azure test resource group (and with it every dummy resource).
# Run inside WSL:  bash scripts/testenv/azure_down.sh
set -uo pipefail

SUB=${SUBSCRIPTION:-9f05b316-4dda-41ce-9ba6-04851d7549ce}
RG=${RG:-onoff-test-rg}

az account set --subscription "$SUB"
echo "deleting resource group $RG (no wait) ..."
az group delete -n "$RG" --yes --no-wait
echo "done."
