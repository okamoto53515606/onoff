"""Domain model shared by every provider and the UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class Kind:
    """Resource kinds onoff knows how to stop and start."""

    EC2 = "ec2"
    ECS_SERVICE = "ecs-service"
    LAMBDA = "lambda"
    GCE = "gce"
    CLOUD_RUN = "cloud-run"
    GAE = "gae"
    GKE_NODE_POOL = "gke-node-pool"
    AZURE_VM = "azure-vm"
    AKS = "aks"
    CONTAINER_APP = "container-app"
    WEB_APP = "web-app"


KIND_LABELS: dict[str, str] = {
    Kind.EC2: "EC2 instance",
    Kind.ECS_SERVICE: "ECS service (Fargate)",
    Kind.LAMBDA: "Lambda function",
    Kind.GCE: "Compute Engine VM",
    Kind.CLOUD_RUN: "Cloud Run service",
    Kind.GAE: "App Engine version",
    Kind.GKE_NODE_POOL: "GKE node pool",
    Kind.AZURE_VM: "Azure VM",
    Kind.AKS: "AKS cluster",
    Kind.CONTAINER_APP: "Container App",
    Kind.WEB_APP: "Web App",
}

# Glyph shown in the state column.
STATE_GLYPHS: dict[str, str] = {
    "running": "●",
    "partial": "◐",
    "stopped": "○",
    "transitioning": "…",
    "unknown": "?",
}


@dataclass
class Resource:
    """One stop/start target."""

    provider: str  # aws / gcp / azure
    account: str  # aws profile, gcp project, azure subscription
    kind: str
    id: str  # cloud identifier (instance id, ARN, resource id ...)
    name: str
    region: str = ""
    status: str = ""  # raw cloud status text
    running: bool | None = None  # None = unknown / not applicable
    tags: dict[str, str] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    comment: str = ""

    @property
    def key(self) -> str:
        """Stable identity used for comments and saved state."""
        return f"{self.provider}:{self.account}:{self.id}"

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    @property
    def state(self) -> str:
        if self.running is None:
            return "unknown"
        return "running" if self.running else "stopped"

    @property
    def glyph(self) -> str:
        return STATE_GLYPHS.get(self.state, "?")

    def matches_tag_filter(self, key: str, value: str | None) -> bool:
        if key not in self.tags:
            return False
        if value is None:
            return True
        return self.tags.get(key) == value
