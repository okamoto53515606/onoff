"""Manual targets for accounts where List permissions are not granted.

When an IAM policy allows Stop/Start on a specific resource but not the List
calls onoff uses for discovery, the resource never appears.  Entries in
``onoff_data/targets.json`` are added to the list instead, so the GUI can still
stop and start them.

Example::

    {
      "aws": [
        {"kind": "ecs-service", "cluster": "test1-ecs", "service": "test1-ecs",
         "region": "ap-northeast-1", "name": "test1-ecs"},
        {"kind": "ec2", "instance_id": "i-0123456789abcdef0",
         "region": "ap-northeast-1", "name": "test-server"}
      ],
      "gcp": [],
      "azure": []
    }
"""

from __future__ import annotations

import json
from typing import Any

from onoff.models import Kind, Resource
from onoff.storage import get_data_dir

FILENAME = "targets.json"

# kind -> ordered (field, label, required) used by the editor in the GUI.
FIELD_SPECS: dict[str, list[tuple[str, str, bool]]] = {
    Kind.EC2: [
        ("instance_id", "Instance ID", True),
        ("region", "Region", True),
        ("name", "Display name", False),
    ],
    Kind.ECS_SERVICE: [
        ("cluster", "Cluster", True),
        ("service", "Service", True),
        ("region", "Region", True),
        ("name", "Display name", False),
    ],
    Kind.LAMBDA: [("region", "Region", True), ("name", "Function name", True)],
    Kind.GCE: [("zone", "Zone", True), ("name", "Instance name", True)],
    Kind.CLOUD_RUN: [("region", "Region", True), ("name", "Service name", True)],
    Kind.GAE: [("service", "Service", True), ("version", "Version", True)],
    Kind.GKE_NODE_POOL: [
        ("cluster", "Cluster", True),
        ("pool", "Node pool", True),
        ("location", "Location (zone or region)", True),
    ],
}
for _kind in (Kind.AZURE_VM, Kind.AKS, Kind.CONTAINER_APP, Kind.WEB_APP):
    FIELD_SPECS[_kind] = [
        ("resource_group", "Resource group", True),
        ("name", "Name", True),
    ]

PROVIDER_KINDS: dict[str, list[str]] = {
    "aws": [Kind.EC2, Kind.ECS_SERVICE, Kind.LAMBDA],
    "gcp": [Kind.GCE, Kind.CLOUD_RUN, Kind.GAE, Kind.GKE_NODE_POOL],
    "azure": [Kind.AZURE_VM, Kind.AKS, Kind.CONTAINER_APP, Kind.WEB_APP],
}


def targets_path():
    return get_data_dir() / FILENAME


def ensure_file() -> None:
    path = targets_path()
    if path.exists():
        return
    path.write_text(
        json.dumps({"aws": [], "gcp": [], "azure": []}, indent=2),
        encoding="utf-8",
    )


def load_all() -> dict[str, Any]:
    try:
        data = json.loads(targets_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def for_account(provider: str, account: str) -> list[Resource]:
    resources: list[Resource] = []
    for entry in load_all().get(provider) or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("account") and entry["account"] != account:
            continue
        resource = _to_resource(provider, account, entry)
        if resource is not None:
            resources.append(resource)
    return resources


def provider_of(kind: str) -> str:
    for provider, kinds in PROVIDER_KINDS.items():
        if kind in kinds:
            return provider
    return ""


def load_entries() -> dict[str, list[dict[str, Any]]]:
    """Entries per provider, without anything that is not an object."""
    data = load_all()
    entries: dict[str, list[dict[str, Any]]] = {}
    for provider in PROVIDER_KINDS:
        raw = data.get(provider)
        entries[provider] = (
            [dict(item) for item in raw if isinstance(item, dict)]
            if isinstance(raw, list)
            else []
        )
    return entries


def save_entries(entries: dict[str, list[dict[str, Any]]]) -> None:
    data = load_all()
    for provider in PROVIDER_KINDS:
        data[provider] = list(entries.get(provider, []))
    save_all(data)


def save_all(data: dict[str, Any]) -> None:
    targets_path().write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def display_name(entry: dict[str, Any]) -> str:
    return str(entry.get("name") or entry.get("service") or entry.get("instance_id") or "")


def describe(entry: dict[str, Any]) -> str:
    """Readable summary of the identifying fields, for the GUI list."""
    spec = FIELD_SPECS.get(str(entry.get("kind")), [])
    parts: list[str] = []
    for key, _label, _required in spec:
        value = str(entry.get(key) or "")
        if key == "name" or not value or value in parts:
            continue
        parts.append(value)
    return ", ".join(parts)


def _to_resource(provider: str, account: str, entry: dict[str, Any]) -> Resource | None:
    kind = entry.get("kind")
    name = str(entry.get("name") or entry.get("service") or entry.get("instance_id") or "")
    region = str(entry.get("region") or entry.get("zone") or "")
    if not kind or not name:
        return None

    meta: dict[str, Any] = {}
    for key in ("cluster", "service", "pool", "location", "zone", "resource_group", "version"):
        if entry.get(key):
            meta[key] = entry[key]

    resource_id = entry.get("id")

    if provider == "aws":
        if kind == Kind.EC2:
            resource_id = resource_id or entry.get("instance_id") or f"manual:ec2:{region}:{name}"
        elif kind == Kind.ECS_SERVICE:
            cluster = entry.get("cluster")
            service = entry.get("service")
            if not cluster or not service:
                return None
            resource_id = resource_id or (
                f"arn:aws:ecs:{region}:{account}:service/{cluster}/{service}"
            )
        elif kind == Kind.LAMBDA:
            resource_id = resource_id or f"manual:lambda:{region}:{name}"
        else:
            return None
    elif provider == "gcp":
        if kind == Kind.GCE:
            zone = entry.get("zone")
            if not zone:
                return None
            meta["zone"] = zone
            resource_id = resource_id or f"projects/{account}/zones/{zone}/instances/{name}"
        elif kind == Kind.CLOUD_RUN:
            resource_id = resource_id or (
                f"projects/{account}/locations/{region}/services/{name}"
            )
        elif kind == Kind.GAE:
            service = entry.get("service")
            version = entry.get("version")
            if not service or not version:
                return None
            resource_id = resource_id or (
                f"apps/{account}/services/{service}/versions/{version}"
            )
        elif kind == Kind.GKE_NODE_POOL:
            if not entry.get("cluster") or not entry.get("pool"):
                return None
            resource_id = resource_id or (
                f"projects/{account}/locations/{entry.get('location', region)}"
                f"/clusters/{entry['cluster']}/nodePools/{entry['pool']}"
            )
        else:
            return None
    elif provider == "azure":
        if kind not in (Kind.AZURE_VM, Kind.AKS, Kind.CONTAINER_APP, Kind.WEB_APP):
            return None
        resource_group = entry.get("resource_group")
        if not resource_group:
            return None
        resource_id = resource_id or f"manual:azure:{kind}:{resource_group}:{name}"
    else:
        return None

    return Resource(
        provider=provider,
        account=account,
        kind=kind,
        id=resource_id,
        name=name,
        region=region,
        status="manual (state not verified)",
        running=None,
        tags={},
        meta={**meta, "manual": True},
    )
