"""Validate the fix path for Cloud Functions (2nd gen) with the onoff SA.

onoff stops a Cloud Run service by PATCHing ``ingress`` on the Cloud Run v2
API.  For a 2nd gen function the backing service is owned by Cloud Functions
and that PATCH fails with

   409 Revision named '<fn>-00001-xxx' with different configuration already exists

whatever the body looks like.  The owner API is Cloud Functions v2, where
``serviceConfig.ingressSettings`` can be changed on its own.

This script proves, with the onoff service account itself, that
``serviceConfig.ingressSettings`` is a working stop/start lever:

   stop  : ALLOW_INTERNAL_ONLY        (load balancer can no longer reach it)
   start : the value saved before the stop

Usage (inside WSL, from the repo root):

    PROJECT=okamo1-153103 FN=onoff-fn-gen2 \
      PYTHONPATH=src uv run --no-project --python 3.12 --with requests \
      --with google-auth python scripts/testenv/gcp_fn_gen2_sa_probe.py

    --restore-to ALLOW_INTERNAL_AND_GCLB   value to return to at the end
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

from onoff.storage import get_data_dir

PROJECT = os.environ.get("PROJECT", "okamo1-153103")
REGION = os.environ.get("REGION", "asia-northeast1")
FN = os.environ.get("FN", "onoff-fn-gen2")
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
BASE = "https://cloudfunctions.googleapis.com/v2"


def session() -> AuthorizedSession:
    info = json.loads((get_data_dir() / "sa.json").read_text(encoding="utf-8"))
    print(f"service account: {info.get('client_email')}")
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return AuthorizedSession(creds)


def call(http: AuthorizedSession, method: str, url: str, body: dict | None = None) -> dict:
    response = http.request(method, url, json=body, timeout=180) if body is not None \
        else http.request(method, url, timeout=180)
    text = response.text
    if response.status_code >= 400:
        print(f"   {method} -> HTTP {response.status_code}: {text[:300]}")
        return {"_error": text}
    return json.loads(text) if text else {}


def wait_op(http: AuthorizedSession, op: dict) -> dict:
    name = op.get("name")
    if not name:
        return op
    for _ in range(120):
        data = call(http, "GET", f"{BASE}/{name}")
        if data.get("done"):
            if data.get("error"):
                print(f"   operation failed: {data['error']}")
            return data
        time.sleep(5)
    return {"_timeout": name}


def set_ingress(http: AuthorizedSession, value: str) -> None:
    url = f"{BASE}/projects/{PROJECT}/locations/{REGION}/functions/{FN}"
    func = call(http, "GET", url)
    print(f"   current ingressSettings: {func.get('serviceConfig', {}).get('ingressSettings')}")
    op = call(http, "PATCH", f"{url}?updateMask=serviceConfig.ingressSettings",
              {"serviceConfig": {"ingressSettings": value}})
    wait_op(http, op)
    func = call(http, "GET", url)
    print(f"   now ingressSettings    : {func.get('serviceConfig', {}).get('ingressSettings')} "
          f"revision={func.get('serviceConfig', {}).get('revision')}")


def lb_status(ip: str) -> str:
    try:
        with urllib.request.urlopen(f"http://{ip}/", timeout=20) as resp:
            return str(resp.status)
    except Exception as exc:  # noqa: BLE001 - the status code is the point
        return f"{type(exc).__name__}: {getattr(exc, 'code', '')}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lb-ip", default=os.environ.get("LB_IP", ""))
    parser.add_argument("--restore-to", default="ALLOW_INTERNAL_AND_GCLB")
    parser.add_argument("--set", dest="set_value", default="",
                        help="only set serviceConfig.ingressSettings and exit")
    args = parser.parse_args()

    http = session()
    url = f"{BASE}/projects/{PROJECT}/locations/{REGION}/functions/{FN}"
    if args.set_value:
        set_ingress(http, args.set_value)
        if args.lb_ip:
            print(f"   load balancer: {lb_status(args.lb_ip)}")
        return 0

    func = call(http, "GET", url)
    before = func.get("serviceConfig", {}).get("ingressSettings")
    print(f"function state: {func.get('state')} ingressSettings={before}")

    print("\n[1] stop via Cloud Functions API (ALLOW_INTERNAL_ONLY)")
    set_ingress(http, "ALLOW_INTERNAL_ONLY")
    if args.lb_ip:
        print(f"   load balancer: {lb_status(args.lb_ip)}")

    print(f"\n[2] start via Cloud Functions API (restore {before})")
    set_ingress(http, before or args.restore_to)
    if args.lb_ip:
        print(f"   load balancer: {lb_status(args.lb_ip)}")

    print("\n[3] the Cloud Run v2 PATCH that onoff uses today")
    run_url = (f"https://run.googleapis.com/v2/projects/{PROJECT}/locations/{REGION}"
               f"/services/{FN}?updateMask=ingress")
    result = call(http, "PATCH", run_url, {"ingress": "INGRESS_TRAFFIC_INTERNAL_ONLY"})
    if "_error" in result:
        print("   -> unusable for a 2nd gen function (see the error above)")
    else:
        print(f"   -> accepted: {str(result)[:200]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
