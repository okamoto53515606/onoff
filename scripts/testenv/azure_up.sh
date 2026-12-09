#!/usr/bin/env bash
# Create dummy Azure resources for onoff testing (VM, Web App, Container App).
# All resources are tagged onoff=managed,test=true.
# Run inside WSL:  bash scripts/testenv/azure_up.sh
# Add WITH_AKS=1 to also create an AKS cluster (slow, ~8 min).
set -uo pipefail

SUB=${SUBSCRIPTION:-9f05b316-4dda-41ce-9ba6-04851d7549ce}
RG=${RG:-onoff-test-rg}
LOC=${LOC:-japaneast}
WEBAPP=${WEBAPP:-onoff-test-webapp-okamo}
WITH_AKS=${WITH_AKS:-0}

echo "subscription=$SUB rg=$RG location=$LOC"

az account set --subscription "$SUB"
az group create -n "$RG" -l "$LOC" --tags onoff=managed test=true -o none
az provider register -n Microsoft.App --wait -o none
az provider register -n Microsoft.Web --wait -o none

echo "== VM =="
az vm create -g "$RG" -n onoff-test-vm --image Ubuntu2204 --size Standard_D2as_v7 \
  --public-ip-address "" --admin-username okamo --generate-ssh-keys \
  --tags onoff=managed test=true -o none && echo "vm created"

echo "== Web App =="
az appservice plan create -g "$RG" -n onoff-test-plan --sku B1 --is-linux \
  --tags onoff=managed test=true -o none
az webapp create -g "$RG" -p onoff-test-plan -n "$WEBAPP" \
  --runtime "PYTHON:3.12" --tags onoff=managed test=true -o none && echo "webapp created"

echo "== Container App =="
az containerapp env create -g "$RG" -n onoff-test-env -l "$LOC" \
  --logs-destination none --tags onoff=managed test=true -o none
az containerapp create -g "$RG" -n onoff-test-aca --environment onoff-test-env \
  --image mcr.microsoft.com/azuredocs/containerapps-helloworld:latest \
  --target-port 80 --ingress external --min-replicas 0 --max-replicas 1 \
  --tags onoff=managed test=true -o none && echo "container app created"

if [ "$WITH_AKS" = "1" ]; then
  echo "== AKS (this takes several minutes) =="
  az aks create -g "$RG" -n onoff-test-aks --node-count 1 --node-vm-size Standard_B2s \
    --tier free --generate-ssh-keys --enable-managed-identity \
    --tags onoff=managed test=true -o none && echo "aks created"
fi

echo "done."
