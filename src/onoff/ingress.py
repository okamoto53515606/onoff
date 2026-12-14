"""Ingress applied to a Cloud Run service (or 2nd gen function) on Start.

Stopping a Cloud Run service works by cutting its ingress, and there is no way
to tell "stopped by onoff" apart from "internal only on purpose".  The value to
restore therefore cannot live in the per-machine state.json: a second PC that
did not run Stop would have nothing to restore from.

Instead each service carries a declared Start ingress (``onoff_data/ingress.json``,
edited from the list).  It is configuration, not state: copy the folder to
another PC and both agree on what Start means.  Anything not declared uses the
default from settings, which is the internal + load balancer value so a mistake
never exposes a service to the internet.
"""

from __future__ import annotations

INGRESS_ALL = "INGRESS_TRAFFIC_ALL"
INGRESS_INTERNAL = "INGRESS_TRAFFIC_INTERNAL_ONLY"
INGRESS_LB = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"

#: What Start applies when a service has no declared value.
DEFAULT_INGRESS = INGRESS_LB

#: Cloud Run ingress -> Cloud Functions (2nd gen) serviceConfig.ingressSettings
RUN_TO_FUNCTIONS = {
    INGRESS_ALL: "ALLOW_ALL",
    INGRESS_INTERNAL: "ALLOW_INTERNAL_ONLY",
    INGRESS_LB: "ALLOW_INTERNAL_AND_GCLB",
}

#: Short labels for the list column.  Keep them narrow.
LABELS = {
    INGRESS_ALL: "Public",
    INGRESS_LB: "Internal+LB",
    INGRESS_INTERNAL: "Internal",
}

#: Choices offered when editing, in the order they are shown.
CHOICES = (INGRESS_LB, INGRESS_ALL, INGRESS_INTERNAL)

DESCRIPTIONS = {
    INGRESS_LB: "Internal + load balancer — reachable only from inside the "
                "project and from a load balancer (recommended default)",
    INGRESS_ALL: "Public — allow direct internet access to the service URL",
    INGRESS_INTERNAL: "Internal only — block the load balancer as well, so the "
                      "service stays stopped even after Start",
}


def label(value: str) -> str:
    return LABELS.get(value, value)


def is_valid(value: str) -> bool:
    return value in LABELS


def decide(declared: str, default: str) -> str:
    """The ingress Start applies: a valid declaration, else the default."""
    if is_valid(declared):
        return declared
    return default if is_valid(default) else DEFAULT_INGRESS
