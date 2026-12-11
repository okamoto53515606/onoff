"""GCP provider using the REST APIs and a service account (portable backend)."""

from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

import requests
from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

from onoff.models import Kind, Resource
from onoff.providers.base import ActionResult, CloudProvider, Progress
from onoff.storage import StateStore

_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
_COMPUTE = "https://compute.googleapis.com/compute/v1"
_RUN = "https://run.googleapis.com/v2"
_APPENGINE = "https://appengine.googleapis.com/v1"
_CONTAINER = "https://container.googleapis.com/v1"
_CLOUDFUNCTIONS = "https://cloudfunctions.googleapis.com/v2"

# A Cloud Functions (2nd gen) function is served by a Cloud Run service that
# Cloud Functions owns. Patching that service on the Cloud Run API always fails
# with 409 "Revision named ... with different configuration already exists",
# whatever the body contains, so the function itself has to be updated through
# the Cloud Functions API.  Its ingress setting uses a different set of names.
_RUN_INGRESS_TO_FUNCTIONS = {
    "INGRESS_TRAFFIC_ALL": "ALLOW_ALL",
    "INGRESS_TRAFFIC_INTERNAL_ONLY": "ALLOW_INTERNAL_ONLY",
    "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER": "ALLOW_INTERNAL_AND_GCLB",
}
_FUNCTIONS_STOPPED = "ALLOW_INTERNAL_ONLY"

# GCP calls the stopped state TERMINATED; show something users understand.
_INSTANCE_STATUS = {
    "RUNNING": "running",
    "TERMINATED": "stopped",
    "STOPPING": "stopping",
    "STAGING": "starting",
    "PROVISIONING": "starting",
    "SUSPENDING": "suspending",
    "SUSPENDED": "suspended",
    "REPAIRING": "repairing",
}


class GcpApiError(RuntimeError):
    pass


class GcpSdkProvider(CloudProvider):
    name = "gcp"

    def __init__(self, project: str, service_account_info: dict[str, Any],
                 state: StateStore) -> None:
        super().__init__(project)
        self._info = service_account_info
        self._state = state
        credentials = service_account.Credentials.from_service_account_info(
            service_account_info, scopes=_SCOPES
        )
        self._http = AuthorizedSession(credentials)

    # -- low level --------------------------------------------------------
    def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        response = self._http.request(method, url, timeout=120, **kwargs)
        if response.status_code >= 400:
            message = response.text[:400]
            raise GcpApiError(f"{method} {url} failed ({response.status_code}): {message}")
        if not response.content:
            return {}
        return response.json()

    def _get(self, url: str) -> dict[str, Any]:
        return self._request("GET", url)

    def _post(self, url: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._request("POST", url, json=body or {})

    def _patch(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", url, json=body)

    def _wait(self, operation: dict[str, Any], timeout: float = 1800.0) -> None:
        """Poll a Compute Engine operation until it is done.

        Compute returns ``name: "operation-..."`` plus a ``selfLink``; the name
        alone is not a URL, which previously made stop/start return too early.
        """
        if not operation:
            return
        if operation.get("done") or operation.get("status") == "DONE":
            return
        url = operation.get("selfLink")
        if not url:
            name = operation.get("name", "")
            scope = operation.get("zone") or operation.get("region") or ""
            if not name or not scope:
                return
            url = f"{scope}/operations/{name}"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data = self._get(url)
            if data.get("status") == "DONE" or data.get("done"):
                error = data.get("error") or {}
                if error.get("errors"):
                    raise GcpApiError(str(error["errors"][0].get("message", error)))
                return
            time.sleep(5)
        raise GcpApiError("Timed out waiting for the GCP operation.")

    # -- interface --------------------------------------------------------
    def check_auth(self) -> tuple[bool, str]:
        try:
            self._get(f"https://cloudresourcemanager.googleapis.com/v1/projects/{self.account}")
        except (GcpApiError, requests.RequestException) as exc:
            return False, str(exc)
        return True, self._info.get("client_email", "")

    def list_resources(self, progress: Progress | None = None) -> list[Resource]:
        if progress:
            progress(f"[{self.account}] listing Compute / Cloud Run / App Engine / GKE ...")
        resources: list[Resource] = []
        nodes: dict[tuple[str, str], int] = {}
        self.last_errors = []

        # Compute Engine
        try:
            aggregated = self._get(
                f"{_COMPUTE}/projects/{self.account}/aggregated/instances"
            )
            for zone_key, zone_data in (aggregated.get("items") or {}).items():
                for inst in zone_data.get("instances", []) or []:
                    labels = inst.get("labels") or {}
                    cluster = labels.get("goog-k8s-cluster-name")
                    pool = labels.get("goog-k8s-node-pool-name")
                    if cluster and pool:
                        nodes[(cluster, pool)] = nodes.get((cluster, pool), 0) + 1
                        continue
                    zone = zone_key.rsplit("/", 1)[-1]
                    raw_status = inst.get("status") or ""
                    resources.append(
                        Resource(
                            provider=self.name,
                            account=self.account,
                            kind=Kind.GCE,
                            id=f"projects/{self.account}/zones/{zone}/instances/{inst['name']}",
                            name=inst["name"],
                            region=zone,
                            status=_INSTANCE_STATUS.get(raw_status, raw_status.lower()),
                            running=raw_status == "RUNNING",
                            tags=labels,
                            meta={"zone": zone,
                                  "type": (inst.get("machineType") or "").rsplit("/", 1)[-1]},
                        )
                    )
        except (GcpApiError, requests.RequestException) as exc:
            self.last_errors.append(f"compute: {exc}")

        # Cloud Run
        try:
            services = self._get(f"{_RUN}/projects/{self.account}/locations/-/services")
            for svc in services.get("services", []) or []:
                full = svc.get("name", "")
                region = full.split("/locations/")[1].split("/")[0] if "/locations/" in full else ""
                ingress = svc.get("ingress") or "INGRESS_TRAFFIC_ALL"
                stopped = ingress == "INGRESS_TRAFFIC_INTERNAL_ONLY"
                resources.append(
                    Resource(
                        provider=self.name,
                        account=self.account,
                        kind=Kind.CLOUD_RUN,
                        id=full,
                        name=svc.get("name", "").rsplit("/", 1)[-1],
                        region=region,
                        status="internal only" if stopped else "serving",
                        running=not stopped,
                        tags=svc.get("labels") or {},
                        meta={"ingress": ingress,
                              "min_scale": ((svc.get("template") or {}).get("scaling")
                                            or {}).get("minInstanceCount"),
                              "managed_by": (svc.get("labels") or {}).get("goog-managed-by", "")},
                    )
                )
        except (GcpApiError, requests.RequestException) as exc:
            self.last_errors.append(f"cloud-run: {exc}")

        # App Engine
        try:
            services_list = self._get(f"{_APPENGINE}/apps/{self.account}/services").get(
                "services", []
            )
            for service in services_list:
                service_id = service.get("id")
                versions = self._get(
                    f"{_APPENGINE}/apps/{self.account}/services/{service_id}/versions"
                ).get("versions", [])
                for ver in versions:
                    stoppable = not bool(ver.get("automaticScaling"))
                    serving = (ver.get("servingStatus") or "").upper() == "SERVING"
                    resources.append(
                        Resource(
                            provider=self.name,
                            account=self.account,
                            kind=Kind.GAE,
                            id=f"apps/{self.account}/services/{service_id}/versions/{ver.get('id')}",
                            name=f"{service_id}/{ver.get('id')}",
                            region="global",
                            status=(ver.get("servingStatus") or "").lower()
                            + ("" if stoppable else " (auto-scaling: cannot stop)"),
                            running=serving,
                            tags=ver.get("labels") or {},
                            meta={"service": service_id, "version": ver.get("id"),
                                  "stoppable": stoppable},
                        )
                    )
        except GcpApiError as exc:
            # 404 means the project has no App Engine application; that is a
            # normal state, not an error.
            message = str(exc)
            if "404" not in message and "not found" not in message.lower():
                self.last_errors.append(f"appengine: {exc}")
        except requests.RequestException as exc:
            self.last_errors.append(f"appengine: {exc}")

        # GKE node pools
        try:
            clusters = self._get(
                f"{_CONTAINER}/projects/{self.account}/locations/-/clusters"
            ).get("clusters", [])
            for cluster in clusters:
                cname = cluster.get("name")
                location = cluster.get("location", "")
                pools = self._get(
                    f"{_CONTAINER}/projects/{self.account}/locations/{location}"
                    f"/clusters/{cname}/nodePools"
                ).get("nodePools", [])
                for pool in pools:
                    pname = pool.get("name")
                    count = nodes.get((cname, pname), pool.get("initialNodeCount") or 0)
                    labels = dict(cluster.get("resourceLabels") or {})
                    labels.update((pool.get("config") or {}).get("labels") or {})
                    resources.append(
                        Resource(
                            provider=self.name,
                            account=self.account,
                            kind=Kind.GKE_NODE_POOL,
                            id=f"projects/{self.account}/locations/{location}/clusters/{cname}"
                               f"/nodePools/{pname}",
                            name=f"{cname}/{pname}",
                            region=location,
                            status=f"{count} nodes",
                            running=count > 0,
                            tags=labels,
                            meta={"cluster": cname, "pool": pname,
                                  "location": location, "nodes": int(count)},
                        )
                    )
        except (GcpApiError, requests.RequestException) as exc:
            self.last_errors.append(f"gke: {exc}")

        resources.sort(key=lambda r: (r.kind, r.region, r.name.lower()))
        return resources

    # -- operations -------------------------------------------------------
    def stop(self, resource: Resource) -> ActionResult:
        try:
            if resource.kind == Kind.GCE:
                op = self._post(
                    f"{_COMPUTE}/projects/{self.account}/zones/{resource.meta['zone']}"
                    f"/instances/{resource.name}/stop"
                )
                self._wait(op)
            elif resource.kind == Kind.CLOUD_RUN:
                if self._is_cloud_function(resource):
                    self._stop_cloud_function(resource)
                else:
                    saved = {"ingress": resource.meta.get("ingress") or "INGRESS_TRAFFIC_ALL",
                             "min_scale": resource.meta.get("min_scale")}
                    if self._state.get(resource.key) is None:
                        self._state.put(resource.key, resource.kind, _now(), saved)
                    op = self._patch(
                        f"{_RUN}/{resource.id}?updateMask=ingress",
                        {"ingress": "INGRESS_TRAFFIC_INTERNAL_ONLY"},
                    )
                    _wait_run(op, self)
            elif resource.kind == Kind.GAE:
                if resource.meta.get("stoppable") is False:
                    return ActionResult.failure(
                        "App Engine automatic-scaling versions cannot be stopped."
                    )
                self._patch(
                    f"{_APPENGINE}/apps/{self.account}/services/{resource.meta['service']}"
                    f"/versions/{resource.meta['version']}?updateMask=servingStatus",
                    {"servingStatus": "STOPPED"},
                )
            elif resource.kind == Kind.GKE_NODE_POOL:
                if self._state.get(resource.key) is None:
                    self._state.put(resource.key, resource.kind, _now(),
                                    {"nodes": resource.meta.get("nodes") or 1})
                self._set_node_count(resource, 0)
            else:
                return ActionResult.failure(f"Unsupported kind: {resource.kind}")
        except (GcpApiError, requests.RequestException, KeyError) as exc:
            return ActionResult.failure(self._explain(resource, exc))
        return ActionResult.success("stopped")

    def start(self, resource: Resource) -> ActionResult:
        saved = (self._state.get(resource.key) or {}).get("data", {})
        try:
            if resource.kind == Kind.GCE:
                op = self._post(
                    f"{_COMPUTE}/projects/{self.account}/zones/{resource.meta['zone']}"
                    f"/instances/{resource.name}/start"
                )
                self._wait(op)
            elif resource.kind == Kind.CLOUD_RUN:
                if self._is_cloud_function(resource):
                    self._start_cloud_function(resource, saved)
                else:
                    # Without a snapshot keep the current ingress (an internal
                    # service must not become public just because Start was pressed).
                    ingress = (saved.get("ingress") or resource.meta.get("ingress")
                               or "INGRESS_TRAFFIC_ALL")
                    op = self._patch(
                        f"{_RUN}/{resource.id}?updateMask=ingress",
                        {"ingress": ingress},
                    )
                    _wait_run(op, self)
            elif resource.kind == Kind.GAE:
                self._patch(
                    f"{_APPENGINE}/apps/{self.account}/services/{resource.meta['service']}"
                    f"/versions/{resource.meta['version']}?updateMask=servingStatus",
                    {"servingStatus": "SERVING"},
                )
            elif resource.kind == Kind.GKE_NODE_POOL:
                nodes = saved.get("nodes") or resource.meta.get("nodes") or 1
                self._set_node_count(resource, int(nodes))
            else:
                return ActionResult.failure(f"Unsupported kind: {resource.kind}")
        except (GcpApiError, requests.RequestException, KeyError) as exc:
            return ActionResult.failure(self._explain(resource, exc))
        self._state.remove(resource.key)
        return ActionResult.success("started")

    def _explain(self, resource: Resource, exc: Exception) -> str:
        """Add the fix for the failures users hit most often."""
        message = str(exc)
        if resource.kind != Kind.CLOUD_RUN:
            return message
        client_email = self._info.get("client_email", "<onoff-service-account>")
        # Both the Cloud Run and the Cloud Functions APIs need actAs on the
        # runtime service account, because every update rolls a new revision.
        if "actas" in message.lower():
            match = _ACT_AS_RE.search(message) or _SA_PATH_RE.search(message)
            target = match.group(1) if match else "<runtime-service-account>"
            message += (
                "\n\nThe function or service runs as that service account and every update "
                "starts a revision as it, so onoff must be allowed to act as it. Ask an "
                "administrator to run:\n"
                f'gcloud iam service-accounts add-iam-policy-binding {target} '
                f'--member="serviceAccount:{client_email}" '
                '--role="roles/iam.serviceAccountUser"'
            )
            return message
        if "cloudfunctions.functions.update" in message:
            message += (
                "\n\nA Cloud Functions (2nd gen) function is updated through the Cloud "
                "Functions API, which needs cloudfunctions.functions.update. Ask an "
                "administrator to run:\n"
                f'gcloud projects add-iam-policy-binding {self.account} '
                f'--member="serviceAccount:{client_email}" '
                '--role="roles/cloudfunctions.developer"'
            )
            return message
        if resource.meta.get("managed_by") == "cloudfunctions":
            message += (" This Cloud Run service belongs to a Cloud Functions (2nd gen) "
                        "function and is managed by Cloud Functions, so changes made here "
                        "may be overwritten on the next deploy.")
        return message

    # -- Cloud Functions (2nd gen) ----------------------------------------
    def _is_cloud_function(self, resource: Resource) -> bool:
        """True when this Cloud Run service is the backend of a gen2 function."""
        # Every listed service carries the label snapshot, even when it is empty.
        if "managed_by" in resource.meta:
            return resource.meta.get("managed_by") == "cloudfunctions"
        # Manual targets carry no label snapshot, so ask Cloud Run for it.
        try:
            data = self._get(f"{_RUN}/{resource.id}")
        except (GcpApiError, requests.RequestException):
            return False
        return (data.get("labels") or {}).get("goog-managed-by") == "cloudfunctions"

    def _function_url(self, resource: Resource) -> str:
        """projects/<project>/locations/<region>/functions/<name>, from the service id."""
        path = resource.id
        if "/services/" in path:
            path = f"{path.split('/services/', 1)[0]}/functions/{path.rsplit('/', 1)[-1]}"
        return f"{_CLOUDFUNCTIONS}/{path}"

    def _function_ingress(self, resource: Resource) -> str:
        data = self._get(self._function_url(resource))
        return (data.get("serviceConfig") or {}).get("ingressSettings") or ""

    def _set_function_ingress(self, resource: Resource, ingress: str) -> None:
        op = self._patch(
            f"{self._function_url(resource)}?updateMask=serviceConfig.ingressSettings",
            {"serviceConfig": {"ingressSettings": ingress}},
        )
        _wait_run(op, self, base=_CLOUDFUNCTIONS)

    def _stop_cloud_function(self, resource: Resource) -> None:
        """Stop by cutting every route in, which is what ingress does for Cloud Run."""
        if self._state.get(resource.key) is None:
            self._state.put(resource.key, resource.kind, _now(),
                            {"ingress_settings": self._function_ingress(resource)})
        self._set_function_ingress(resource, _FUNCTIONS_STOPPED)

    def _start_cloud_function(self, resource: Resource, saved: dict[str, Any]) -> None:
        # Without a snapshot restore what the listing saw, so a function that was
        # already internal does not become public because Start was pressed.
        wanted = (saved.get("ingress_settings")
                  or _RUN_INGRESS_TO_FUNCTIONS.get(resource.meta.get("ingress") or "", "ALLOW_ALL"))
        self._set_function_ingress(resource, wanted)

    def _set_node_count(self, resource: Resource, count: int) -> None:
        location = resource.meta["location"]
        suffix = location.rsplit("-", 1)[-1]
        scope = "zones" if len(suffix) == 1 and suffix.isalpha() else "locations"
        url = (
            f"{_CONTAINER}/projects/{self.account}/{scope}/{location}"
            f"/clusters/{resource.meta['cluster']}/nodePools/{resource.meta['pool']}/setSize"
        )
        op = self._post(url, {"nodeCount": count})
        name = op.get("name", "")
        if name:
            deadline = time.monotonic() + 1800
            op_url = op.get("selfLink") or (
                f"{_CONTAINER}/projects/{self.account}/{scope}/{location}/operations/{name}"
            )
            while time.monotonic() < deadline:
                data = self._get(op_url)
                if data.get("status") == "DONE":
                    return
                time.sleep(10)
            raise GcpApiError("Timed out resizing the node pool.")


def _wait_run(op: dict[str, Any], provider: GcpSdkProvider, base: str = _RUN) -> None:
    name = op.get("name", "")
    if not name:
        return
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        data = provider._get(f"{base}/{name}")
        if data.get("done"):
            error = data.get("error")
            if error:
                raise GcpApiError(str(error))
            return
        time.sleep(5)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


_ACT_AS_RE = re.compile(r"service account ([\w.-]+@[\w.-]+\.iam\.gserviceaccount\.com)")
_SA_PATH_RE = re.compile(r"serviceAccounts/([\w.-]+@[\w.-]+\.iam\.gserviceaccount\.com)")
