"""Round-trip the declarative Start ingress against real Cloud Run resources.

For every ingress pattern (Public / Internal+LB / Internal only), and for both
a plain Cloud Run service and a Cloud Functions (2nd gen) function:

    1. put the resource into that pattern (as if that is how it was deployed)
    2. declare the same pattern in onoff_data/ingress.json
    3. onoff Start -> Stop -> Start, checking the live value after each step

Then remove the declaration and check that Start falls back to the default.
state.json is checked to stay empty throughout: the value comes from the
declaration, never from a per-PC snapshot.

Usage (inside WSL, from the repo root):

    PROJECT=okamo1-153103 SERVICE=onoff-test-run FUNCTION=onoff-fn-gen2 \
      PYTHONPATH=src uv run --no-project --python 3.12 --with requests \
      --with google-auth python scripts/testenv/gcp_ingress_roundtrip.py
"""

from __future__ import annotations

import json
import os
import sys

from onoff import ingress
from onoff.models import Kind, Resource
from onoff.providers import gcp_sdk
from onoff.providers.gcp_sdk import GcpSdkProvider, _wait_run
from onoff.storage import IngressStore, StateStore, get_data_dir

PROJECT = os.environ.get("PROJECT", "okamo1-153103")
REGION = os.environ.get("REGION", "asia-northeast1")
SERVICE = os.environ.get("SERVICE", "onoff-test-run")
FUNCTION = os.environ.get("FUNCTION", "onoff-fn-gen2")

STOPPED = ingress.INGRESS_INTERNAL


def provider() -> GcpSdkProvider:
    info = json.loads((get_data_dir() / "sa.json").read_text(encoding="utf-8"))
    print(f"service account: {info.get('client_email')}")
    return GcpSdkProvider(PROJECT, info, StateStore())


def actual(p: GcpSdkProvider, res: Resource) -> str:
    """Current ingress of the resource, in Cloud Run terms."""
    if p._is_cloud_function(res):  # noqa: SLF001 - test helper
        setting = p._function_ingress(res)  # noqa: SLF001
        for run_value, function_value in ingress.RUN_TO_FUNCTIONS.items():
            if function_value == setting:
                return run_value
        return setting
    data = p._get(f"{gcp_sdk._RUN}/{res.id}")
    return data.get("ingress") or ""


def set_actual(p: GcpSdkProvider, res: Resource, value: str) -> None:
    """Put the resource into an ingress pattern directly (test setup)."""
    if p._is_cloud_function(res):  # noqa: SLF001
        p._set_function_ingress(res, ingress.RUN_TO_FUNCTIONS[value])  # noqa: SLF001
        return
    op = p._patch(f"{gcp_sdk._RUN}/{res.id}?updateMask=ingress", {"ingress": value})
    _wait_run(op, p)


def expect(label: str, got: str, want: str) -> bool:
    ok = got == want
    print(f"      {label:<18} {ingress.label(got):<12} "
          f"({'ok' if ok else f'expected {ingress.label(want)}'})")
    return ok


def find(resources: list[Resource], name: str) -> Resource:
    for res in resources:
        if res.kind == Kind.CLOUD_RUN and res.name == name:
            return res
    raise SystemExit(f"{name} not found in the listing")


def run_pattern(p: GcpSdkProvider, store: IngressStore, res: Resource,
                pattern: str, stopped: str) -> bool:
    print(f"\n  pattern {ingress.label(pattern)}")
    set_actual(p, res, pattern)
    store.set(res.key, pattern)
    ok = True

    for step in ("start", "stop", "start"):
        result = getattr(p, step)(res)
        print(f"    onoff {step}: ok={result.ok} {result.message.splitlines()[0][:80]}")
        ok &= result.ok
        want = stopped if step == "stop" else pattern
        ok &= expect(f"after {step}", actual(p, res), want)
    return ok


def run_default(p: GcpSdkProvider, store: IngressStore, res: Resource,
                stopped: str) -> bool:
    print("\n  no declaration (default)")
    store.set(res.key, "")
    set_actual(p, res, stopped)
    result = p.start(res)
    print(f"    onoff start: ok={result.ok}")
    ok = result.ok and expect("after start", actual(p, res),
                              p._default_ingress)  # noqa: SLF001
    return ok


def main() -> int:
    only = os.environ.get("ONLY", "").strip().lower()
    p = provider()
    store = IngressStore()
    resources = p.list_resources()
    targets = [
        (find(resources, SERVICE), STOPPED),
        (find(resources, FUNCTION), STOPPED),
    ]
    if only in ("service", "function"):
        targets = [t for t in targets
                   if (only == "service") != p._is_cloud_function(t[0])]  # noqa: SLF001

    ok = True
    for res, stopped in targets:
        print(f"\n== {res.name} ({'2nd gen function' if p._is_cloud_function(res) else 'Cloud Run'})")  # noqa: SLF001
        for pattern in (ingress.INGRESS_ALL, ingress.INGRESS_LB, ingress.INGRESS_INTERNAL):
            ok &= run_pattern(p, store, res, pattern, stopped)
        ok &= run_default(p, store, res, stopped)

    print("\nstate.json:", json.dumps(StateStore().all(), ensure_ascii=False))
    ok &= StateStore().all() == {}

    print("\nRESULT:", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
