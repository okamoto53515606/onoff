"""Azure provider using the ARM REST API and a service principal (portable backend)."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

import msal
import requests

from onoff.models import Kind, Resource
from onoff.providers.base import ActionResult, CloudProvider, Progress
from onoff.storage import StateStore

_ARM = "https://management.azure.com"
_API_VM = "2024-07-01"
_API_AKS = "2024-08-01"
_API_ACA = "2024-03-01"
_API_WEB = "2024-11-01"


def _resource_group(resource_id: str) -> str:
    parts = resource_id.split("/")
    lowered = [p.lower() for p in parts]
    if "resourcegroups" in lowered:
        index = lowered.index("resourcegroups")
        if index + 1 < len(parts):
            return parts[index + 1]
    return ""


class AzureApiError(RuntimeError):
    pass


class AzureSdkProvider(CloudProvider):
    name = "azure"

    def __init__(self, subscription: str, credentials: dict[str, Any],
                 state: StateStore) -> None:
        super().__init__(subscription)
        self._creds = credentials
        self._state = state
        self._app = msal.ConfidentialClientApplication(
            credentials["client_id"],
            authority=f"https://login.microsoftonline.com/{credentials['tenant_id']}",
            client_credential=credentials["client_secret"],
        )
        self._token: str | None = None
        self._expires: datetime | None = None
        self._http = requests.Session()

    # -- http -------------------------------------------------------------
    def _access_token(self) -> str:
        if self._token and self._expires and datetime.now() < self._expires:
            return self._token
        result = self._app.acquire_token_for_client(
            scopes=["https://management.azure.com/.default"]
        )
        if "access_token" not in result:
            raise AzureApiError(
                f"Azure login failed: {result.get('error_description', result.get('error'))}"
            )
        self._token = result["access_token"]
        self._expires = datetime.now() + timedelta(seconds=int(result.get("expires_in", 3600)) - 120)
        return self._token

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        response = self._http.request(method, url, headers=headers, timeout=120, **kwargs)
        if response.status_code >= 400:
            raise AzureApiError(
                f"{method} {url} failed ({response.status_code}): {response.text[:400]}"
            )
        return response

    def _get(self, url: str) -> dict[str, Any]:
        response = self._request("GET", url)
        return response.json() if response.content else {}

    def _post(self, url: str) -> requests.Response:
        return self._request("POST", url, json={})

    def _wait(self, response: requests.Response, timeout: float = 1800.0) -> None:
        if response.status_code not in (200, 201, 202):
            return
        target = response.headers.get("Azure-AsyncOperation") or response.headers.get("Location")
        if not target:
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            check = self._request("GET", target)
            try:
                body = check.json()
            except ValueError:
                body = {}
            status = (body.get("status") or "").lower()
            if status in ("succeeded", "failed", "canceled"):
                if status != "succeeded":
                    raise AzureApiError(f"Azure operation {status}: {body}")
                return
            if check.status_code in (200, 201, 204) and not body:
                return
            time.sleep(5)
        raise AzureApiError("Timed out waiting for the Azure operation.")

    # -- interface --------------------------------------------------------
    def check_auth(self) -> tuple[bool, str]:
        try:
            self._get(f"{_ARM}/subscriptions/{self.account}?api-version=2022-12-01")
        except (AzureApiError, requests.RequestException) as exc:
            return False, str(exc)
        return True, f"{self._creds.get('client_id', '')} ({self.account})"

    def list_resources(self, progress: Progress | None = None) -> list[Resource]:
        if progress:
            progress(f"[{self.account}] listing VMs / AKS / Container Apps / Web Apps ...")
        resources: list[Resource] = []
        self.last_errors = []

        # Virtual machines
        try:
            vms = self._get(
                f"{_ARM}/subscriptions/{self.account}/providers/Microsoft.Compute/virtualMachines"
                f"?api-version={_API_VM}"
            ).get("value", [])
            for vm in vms:
                statuses: list[dict[str, Any]] = []
                try:
                    view = self._get(f"{_ARM}{vm.get('id', '')}/instanceView"
                                     f"?api-version={_API_VM}")
                    statuses = view.get("statuses", [])
                except (AzureApiError, requests.RequestException):
                    pass
                power = next(
                    (s.get("code", "") for s in statuses if s.get("code", "").startswith("PowerState/")),
                    "",
                )
                resources.append(
                    Resource(
                        provider=self.name,
                        account=self.account,
                        kind=Kind.AZURE_VM,
                        id=vm.get("id", ""),
                        name=vm.get("name", ""),
                        region=vm.get("location", ""),
                        status=power.replace("PowerState/", "") or "unknown",
                        running=power == "PowerState/running",
                        tags=vm.get("tags") or {},
                        meta={"resource_group": _resource_group(vm.get("id", "")),
                              "size": ((vm.get("properties") or {}).get("hardwareProfile")
                                       or {}).get("vmSize", "")},
                    )
                )
        except (AzureApiError, requests.RequestException) as exc:
            self.last_errors.append(f"vm: {exc}")

        # AKS
        try:
            clusters = self._get(
                f"{_ARM}/subscriptions/{self.account}/providers/Microsoft.ContainerService"
                f"/managedClusters?api-version={_API_AKS}"
            ).get("value", [])
            for cluster in clusters:
                power = (((cluster.get("properties") or {}).get("powerState") or {})
                         .get("code") or "Running")
                resources.append(
                    Resource(
                        provider=self.name,
                        account=self.account,
                        kind=Kind.AKS,
                        id=cluster.get("id", ""),
                        name=cluster.get("name", ""),
                        region=cluster.get("location", ""),
                        status=power.lower(),
                        running=power.lower() != "stopped",
                        tags=cluster.get("tags") or {},
                        meta={"resource_group": _resource_group(cluster.get("id", ""))},
                    )
                )
        except (AzureApiError, requests.RequestException) as exc:
            self.last_errors.append(f"aks: {exc}")

        # Container Apps
        try:
            apps = self._get(
                f"{_ARM}/subscriptions/{self.account}/providers/Microsoft.App/containerApps"
                f"?api-version={_API_ACA}"
            ).get("value", [])
            for app in apps:
                rg = _resource_group(app.get("id", ""))
                name = app.get("name", "")
                active: list[str] = []
                try:
                    revisions = self._get(
                        f"{_ARM}/subscriptions/{self.account}/resourceGroups/{rg}"
                        f"/providers/Microsoft.App/containerApps/{name}/revisions"
                        f"?api-version={_API_ACA}"
                    ).get("value", [])
                    active = [
                        r.get("name", "") for r in revisions
                        if (r.get("properties") or {}).get("active")
                    ]
                except (AzureApiError, requests.RequestException):
                    pass
                resources.append(
                    Resource(
                        provider=self.name,
                        account=self.account,
                        kind=Kind.CONTAINER_APP,
                        id=app.get("id", ""),
                        name=name,
                        region=app.get("location", ""),
                        status=f"{len(active)} active revision(s)" if active else "no active revision",
                        running=bool(active),
                        tags=app.get("tags") or {},
                        meta={"resource_group": rg},
                    )
                )
        except (AzureApiError, requests.RequestException) as exc:
            self.last_errors.append(f"container-app: {exc}")

        # Web Apps
        try:
            sites = self._get(
                f"{_ARM}/subscriptions/{self.account}/providers/Microsoft.Web/sites"
                f"?api-version={_API_WEB}"
            ).get("value", [])
            for site in sites:
                state = (site.get("properties") or {}).get("state") or ""
                resources.append(
                    Resource(
                        provider=self.name,
                        account=self.account,
                        kind=Kind.WEB_APP,
                        id=site.get("id", ""),
                        name=site.get("name", ""),
                        region=site.get("location", ""),
                        status=state.lower() or "unknown",
                        running=state.lower() == "running",
                        tags=site.get("tags") or {},
                        meta={"resource_group": _resource_group(site.get("id", ""))},
                    )
                )
        except (AzureApiError, requests.RequestException) as exc:
            self.last_errors.append(f"web-app: {exc}")

        resources.sort(key=lambda r: (r.kind, r.region, r.name.lower()))
        return resources

    # -- operations -------------------------------------------------------
    def _vm_url(self, resource: Resource, action: str) -> str:
        return (
            f"{_ARM}/subscriptions/{self.account}/resourceGroups/"
            f"{resource.meta['resource_group']}/providers/Microsoft.Compute/virtualMachines/"
            f"{resource.name}/{action}?api-version={_API_VM}"
        )

    def stop(self, resource: Resource) -> ActionResult:
        try:
            if resource.kind == Kind.AZURE_VM:
                self._wait(self._post(self._vm_url(resource, "deallocate")))
            elif resource.kind == Kind.AKS:
                self._wait(self._post(
                    f"{_ARM}/subscriptions/{self.account}/resourceGroups/"
                    f"{resource.meta['resource_group']}/providers/Microsoft.ContainerService/"
                    f"managedClusters/{resource.name}/stop?api-version={_API_AKS}"
                ))
            elif resource.kind == Kind.WEB_APP:
                self._wait(self._post(
                    f"{_ARM}/subscriptions/{self.account}/resourceGroups/"
                    f"{resource.meta['resource_group']}/providers/Microsoft.Web/sites/"
                    f"{resource.name}/stop?api-version={_API_WEB}"
                ))
            elif resource.kind == Kind.CONTAINER_APP:
                active = self._active_revisions(resource)
                if self._state.get(resource.key) is None:
                    self._state.put(resource.key, resource.kind, _now(), {"active": active})
                for revision in active:
                    self._post(self._revision_url(resource, revision, "deactivate"))
            else:
                return ActionResult.failure(f"Unsupported kind: {resource.kind}")
        except (AzureApiError, requests.RequestException, KeyError) as exc:
            return ActionResult.failure(str(exc))
        return ActionResult.success("stopped")

    def start(self, resource: Resource) -> ActionResult:
        saved = (self._state.get(resource.key) or {}).get("data", {})
        try:
            if resource.kind == Kind.AZURE_VM:
                self._wait(self._post(self._vm_url(resource, "start")))
            elif resource.kind == Kind.AKS:
                self._wait(self._post(
                    f"{_ARM}/subscriptions/{self.account}/resourceGroups/"
                    f"{resource.meta['resource_group']}/providers/Microsoft.ContainerService/"
                    f"managedClusters/{resource.name}/start?api-version={_API_AKS}"
                ))
            elif resource.kind == Kind.WEB_APP:
                self._wait(self._post(
                    f"{_ARM}/subscriptions/{self.account}/resourceGroups/"
                    f"{resource.meta['resource_group']}/providers/Microsoft.Web/sites/"
                    f"{resource.name}/start?api-version={_API_WEB}"
                ))
            elif resource.kind == Kind.CONTAINER_APP:
                for revision in saved.get("active") or self._active_revisions(resource):
                    self._post(self._revision_url(resource, revision, "activate"))
            else:
                return ActionResult.failure(f"Unsupported kind: {resource.kind}")
        except (AzureApiError, requests.RequestException, KeyError) as exc:
            return ActionResult.failure(str(exc))
        self._state.remove(resource.key)
        return ActionResult.success("started")

    # -- container apps ---------------------------------------------------
    def _revisions(self, resource: Resource) -> list[dict[str, Any]]:
        return self._get(
            f"{_ARM}/subscriptions/{self.account}/resourceGroups/{resource.meta['resource_group']}"
            f"/providers/Microsoft.App/containerApps/{resource.name}/revisions"
            f"?api-version={_API_ACA}"
        ).get("value", [])

    def _active_revisions(self, resource: Resource) -> list[str]:
        return [
            r.get("name", "") for r in self._revisions(resource)
            if (r.get("properties") or {}).get("active")
        ]

    def _revision_url(self, resource: Resource, revision: str, action: str) -> str:
        return (
            f"{_ARM}/subscriptions/{self.account}/resourceGroups/{resource.meta['resource_group']}"
            f"/providers/Microsoft.App/containerApps/{resource.name}/revisions/{revision}"
            f"/{action}?api-version={_API_ACA}"
        )


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
