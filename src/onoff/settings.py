"""Application settings (non-secret) stored as onoff_data/config.json."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from onoff.ingress import DEFAULT_INGRESS, is_valid as is_ingress
from onoff.storage import JsonStore


@dataclass
class AwsSettings:
    profiles: list[str] = field(default_factory=list)
    default_profile: str = ""


@dataclass
class GcpSettings:
    project: str = ""
    # Ingress that Start applies to a Cloud Run service with no declared value.
    default_cloudrun_ingress: str = DEFAULT_INGRESS


@dataclass
class AzureSettings:
    subscription: str = ""
    tenant: str = ""


@dataclass
class FilterSettings:
    require_tag: bool = True
    tag_key: str = "onoff"
    tag_value: str = "managed"
    # Resource IDs containing one of these strings are always shown, even with
    # the tag filter on. App Engine versions cannot carry labels, for example.
    always_include: list[str] = field(default_factory=list)


@dataclass
class Settings:
    aws: AwsSettings = field(default_factory=AwsSettings)
    gcp: GcpSettings = field(default_factory=GcpSettings)
    azure: AzureSettings = field(default_factory=AzureSettings)
    filter: FilterSettings = field(default_factory=FilterSettings)

    # -- serialisation ----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "aws": {
                "profiles": list(self.aws.profiles),
                "default_profile": self.aws.default_profile,
            },
            "gcp": {
                "project": self.gcp.project,
                "default_cloudrun_ingress": self.gcp.default_cloudrun_ingress,
            },
            "azure": {
                "subscription": self.azure.subscription,
                "tenant": self.azure.tenant,
            },
            "filter": {
                "require_tag": self.filter.require_tag,
                "tag_key": self.filter.tag_key,
                "tag_value": self.filter.tag_value,
                "always_include": list(self.filter.always_include),
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        def pick(section: str, name: str, default: Any) -> Any:
            value = data.get(section, {}).get(name, default)
            return default if value is None else value

        azure_defaults = AzureSettings()

        gcp_defaults = GcpSettings()
        default_ingress = pick("gcp", "default_cloudrun_ingress", gcp_defaults.default_cloudrun_ingress)

        return cls(
            aws=AwsSettings(
                profiles=list(pick("aws", "profiles", [])),
                default_profile=pick("aws", "default_profile", ""),
            ),
            gcp=GcpSettings(
                project=pick("gcp", "project", ""),
                default_cloudrun_ingress=(
                    default_ingress if is_ingress(default_ingress)
                    else gcp_defaults.default_cloudrun_ingress
                ),
            ),
            azure=AzureSettings(
                subscription=pick("azure", "subscription", azure_defaults.subscription),
                tenant=pick("azure", "tenant", azure_defaults.tenant),
            ),
            filter=FilterSettings(
                require_tag=bool(pick("filter", "require_tag", True)),
                tag_key=pick("filter", "tag_key", "onoff"),
                tag_value=pick("filter", "tag_value", "managed"),
                always_include=list(pick("filter", "always_include", [])),
            ),
        )


class SettingsStore:
    def __init__(self) -> None:
        self._store = JsonStore("config.json", {})

    def load(self) -> Settings:
        data = self._store.load()
        return Settings.from_dict(data if isinstance(data, dict) else {})

    def save(self, settings: Settings) -> None:
        self._store.save(settings.to_dict())
