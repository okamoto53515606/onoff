"""AWS provider using boto3 (portable backend).

Same behaviour as the WSL/CLI provider, but credentials come from the vault and
no external CLI is required.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from onoff import targets
from onoff.models import Kind, Resource
from onoff.providers.base import ActionResult, CloudProvider, Progress
from onoff.storage import StateStore

_STATES = ("pending", "running", "stopping", "stopped")


class AwsSdkProvider(CloudProvider):
    name = "aws"

    def __init__(self, profile: str, credentials: dict[str, Any], state: StateStore) -> None:
        super().__init__(profile)
        self._creds = credentials
        self._state = state

    # -- helpers ----------------------------------------------------------
    def _session(self) -> boto3.Session:
        return boto3.Session(
            aws_access_key_id=self._creds["access_key_id"],
            aws_secret_access_key=self._creds["secret_access_key"],
            aws_session_token=self._creds.get("session_token") or None,
        )

    def _clients(self, region: str) -> dict[str, Any]:
        session = self._session()
        return {
            "ec2": session.client("ec2", region_name=region),
            "ecs": session.client("ecs", region_name=region),
            "lambda": session.client("lambda", region_name=region),
            "aas": session.client("application-autoscaling", region_name=region),
            "tagging": session.client("resourcegroupstaggingapi", region_name=region),
        }

    # -- interface --------------------------------------------------------
    def check_auth(self) -> tuple[bool, str]:
        try:
            identity = self._session().client("sts", region_name="us-east-1").get_caller_identity()
        except (ClientError, BotoCoreError) as exc:
            return False, str(exc)
        return True, identity.get("Arn", "")

    def list_resources(self, progress: Progress | None = None) -> list[Resource]:
        if progress:
            progress(f"[{self.account}] listing EC2 / ECS / Lambda ...")
        resources: list[Resource] = []
        self.last_errors = []
        regions = self._discovery_regions()
        with ThreadPoolExecutor(max_workers=8) as pool:
            for chunk in pool.map(self._list_region, regions):
                resources.extend(chunk)
        resources.sort(key=lambda r: (r.kind, r.region, r.name.lower()))
        return resources

    def _discovery_regions(self) -> list[str]:
        """Regions to scan for resources.

        ``ec2:DescribeRegions`` cannot be granted for a single resource, so a
        least-privilege policy (Stop/Start on one instance or one service) does
        not include it.  Failing here used to abort the whole listing, which
        also dropped the manual targets -- the only useful thing such an
        account can do.  Fall back to the regions the user actually named.
        """
        try:
            data = self._session().client("ec2", region_name="us-east-1").describe_regions()
        except (ClientError, BotoCoreError) as exc:
            self.last_errors.append(
                f"describe_regions: {exc} -- falling back to configured regions"
            )
        else:
            return [r["RegionName"] for r in data.get("Regions", [])]
        return self._fallback_regions()

    def _fallback_regions(self) -> list[str]:
        regions = [r.region for r in targets.for_account(self.name, self.account) if r.region]
        for name in ("AWS_REGION", "AWS_DEFAULT_REGION"):
            value = os.environ.get(name)
            if value:
                regions.append(value)
        default = self._session().region_name
        if default:
            regions.append(default)
        if not regions:
            regions.append("us-east-1")
        return list(dict.fromkeys(regions))

    def _list_region(self, region: str) -> list[Resource]:
        items: list[Resource] = []
        try:
            clients = self._clients(region)
        except BotoCoreError as exc:
            self.last_errors.append(f"{region}: {exc}")
            return items

        # EC2
        try:
            data = clients["ec2"].describe_instances(
                Filters=[{"Name": "instance-state-name", "Values": list(_STATES)}]
            )
            for reservation in data["Reservations"]:
                for inst in reservation["Instances"]:
                    tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
                    state = inst["State"]["Name"]
                    items.append(
                        Resource(
                            provider=self.name,
                            account=self.account,
                            kind=Kind.EC2,
                            id=inst["InstanceId"],
                            name=tags.get("Name") or inst["InstanceId"],
                            region=region,
                            status=state,
                            running=state in ("running", "pending"),
                            tags=tags,
                            meta={"type": inst.get("InstanceType", "")},
                        )
                    )
        except (ClientError, BotoCoreError) as exc:
            self.last_errors.append(f"{region}/ec2: {exc}")

        # ECS
        try:
            cluster_arns = clients["ecs"].list_clusters().get("clusterArns", [])
            if cluster_arns:
                clusters = clients["ecs"].describe_clusters(clusters=cluster_arns)["clusters"]
                for cluster in clusters:
                    if cluster.get("status") != "ACTIVE":
                        continue
                    cluster_arn = cluster["clusterArn"]
                    cluster_name = cluster_arn.rsplit("/", 1)[-1]
                    service_arns = clients["ecs"].list_services(cluster=cluster_arn).get(
                        "serviceArns", []
                    )
                    for i in range(0, len(service_arns), 10):
                        chunk = service_arns[i : i + 10]
                        detail = clients["ecs"].describe_services(
                            cluster=cluster_arn, services=chunk, include=["TAGS"]
                        )
                        for svc in detail.get("services", []):
                            if svc.get("status") != "ACTIVE":
                                continue
                            tags = {t["key"]: t["value"] for t in svc.get("tags", [])}
                            desired = svc.get("desiredCount", 0)
                            items.append(
                                Resource(
                                    provider=self.name,
                                    account=self.account,
                                    kind=Kind.ECS_SERVICE,
                                    id=svc["serviceArn"],
                                    name=f"{cluster_name}/{svc['serviceName']}",
                                    region=region,
                                    status=f"desired={desired}",
                                    running=desired > 0,
                                    tags=tags,
                                    meta={"cluster": cluster_name,
                                          "service": svc["serviceName"],
                                          "desired": desired},
                                )
                            )
        except (ClientError, BotoCoreError) as exc:
            self.last_errors.append(f"{region}/ecs: {exc}")

        # Lambda
        try:
            functions = clients["lambda"].list_functions().get("Functions", [])
            tags_by_arn: dict[str, dict[str, str]] = {}
            if functions:
                paginator = clients["tagging"].get_paginator("get_resources")
                for page in paginator.paginate(ResourceTypeFilters=["lambda:function"]):
                    for mapping in page.get("ResourceTagMappingList", []):
                        tags_by_arn[mapping["ResourceARN"]] = {
                            t["Key"]: t["Value"] for t in mapping.get("Tags", [])
                        }
            concurrency = self._lambda_concurrency(clients["lambda"], functions)
            for fn in functions:
                reserved = concurrency.get(fn["FunctionArn"])
                paused = reserved == 0
                res = Resource(
                    provider=self.name,
                    account=self.account,
                    kind=Kind.LAMBDA,
                    id=fn["FunctionArn"],
                    name=fn["FunctionName"],
                    region=region,
                    status="paused (concurrency=0)" if paused else "active",
                    running=not paused,
                    tags=tags_by_arn.get(fn["FunctionArn"], {}),
                    meta={"runtime": fn.get("Runtime", "")},
                )
                items.append(res)
        except (ClientError, BotoCoreError) as exc:
            self.last_errors.append(f"{region}/lambda: {exc}")

        return items

    def _lambda_concurrency(self, client: Any, functions: list[dict[str, Any]]) -> dict[str, int]:
        """Reserved concurrency per function ARN, read from Lambda itself.

        The local snapshot only records how to restore a function; using it to
        decide the status made the same account look different when it was
        registered under two labels.
        """
        result: dict[str, int | None] = {}

        def fetch(function: dict[str, Any]) -> tuple[str, int | None]:
            value = client.get_function_concurrency(
                FunctionName=function["FunctionName"]
            ).get("ReservedConcurrentExecutions")
            return function["FunctionArn"], value

        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(fetch, fn): fn for fn in functions}
            for future in as_completed(futures):
                try:
                    arn, value = future.result()
                except (ClientError, BotoCoreError) as exc:
                    if not any(e.startswith("lambda concurrency") for e in self.last_errors):
                        self.last_errors.append(f"lambda concurrency: {exc}")
                    continue
                if value is not None:
                    result[arn] = int(value)
        return result

    # -- manual targets ---------------------------------------------------
    def verify(self, resource: Resource) -> Resource | None:
        """Read the live state of a manual target.

        A least-privilege policy usually still grants DescribeServices /
        DescribeInstances / GetFunctionConcurrency on the named resource, so a
        manual target does not have to stay at "state not verified".
        """
        try:
            if resource.kind == Kind.EC2:
                return self._verify_ec2(resource)
            if resource.kind == Kind.ECS_SERVICE:
                return self._verify_ecs(resource)
            if resource.kind == Kind.LAMBDA:
                return self._verify_lambda(resource)
        except (ClientError, BotoCoreError, KeyError, IndexError) as exc:
            # Say why, and in which region: a manual target with the wrong region
            # used to stay silently at "state not verified".
            self.last_errors.append(
                f"verify {resource.name} in {resource.region or '?'}: {exc}"
            )
            return None
        return None

    def _verify_ec2(self, resource: Resource) -> Resource | None:
        if not resource.id.startswith("i-"):
            self.last_errors.append(
                f"verify {resource.name}: no instance_id, cannot read the state"
            )
            return None
        ec2 = self._session().client("ec2", region_name=resource.region)
        data = ec2.describe_instances(InstanceIds=[resource.id])
        reservations = data.get("Reservations") or []
        instances = reservations[0].get("Instances", []) if reservations else []
        if not instances:
            self.last_errors.append(
                f"verify {resource.name}: not found in {resource.region}"
            )
            return None
        inst = instances[0]
        tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
        state = inst["State"]["Name"]
        return replace(
            resource,
            name=tags.get("Name") or resource.name,
            status=state,
            running=state in ("running", "pending"),
            tags=tags,
            meta={**resource.meta, "type": inst.get("InstanceType", "")},
        )

    def _verify_ecs(self, resource: Resource) -> Resource | None:
        # Names, not resource.id: a manual target builds its id from the profile
        # name, which is not the numeric account id and would be rejected with
        # "AccountIDs mismatch".  stop() addresses the service the same way.
        cluster = str(resource.meta.get("cluster") or "")
        if not cluster and ":service/" in resource.id:
            cluster = resource.id.split(":service/", 1)[1].rsplit("/", 1)[0]
        if not cluster:
            return None
        service = str(resource.meta.get("service") or resource.name.rsplit("/", 1)[-1])
        ecs = self._session().client("ecs", region_name=resource.region)
        detail = ecs.describe_services(cluster=cluster, services=[service])
        services = detail.get("services") or []
        if not services or services[0].get("status") == "MISSING":
            self.last_errors.append(
                f"verify {resource.name}: service not found in {resource.region}"
            )
            return None
        svc = services[0]
        desired = svc.get("desiredCount", 0)
        status = f"desired={desired}"
        if svc.get("status") and svc["status"] != "ACTIVE":
            status += f" ({svc['status'].lower()})"
        return replace(
            resource,
            name=f"{cluster}/{svc.get('serviceName', service)}",
            status=status,
            running=desired > 0,
            meta={**resource.meta, "cluster": cluster,
                  "service": svc.get("serviceName", service),
                  "desired": desired,
                  "running_count": svc.get("runningCount", 0)},
        )

    def _verify_lambda(self, resource: Resource) -> Resource | None:
        client = self._session().client("lambda", region_name=resource.region)
        try:
            data = client.get_function_concurrency(FunctionName=resource.name)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
                self.last_errors.append(
                    f"verify {resource.name}: function not found in {resource.region}"
                )
                return None
            raise
        reserved = data.get("ReservedConcurrentExecutions")
        paused = reserved == 0
        return replace(
            resource,
            status="paused (concurrency=0)" if paused else "active",
            running=not paused,
            meta={**resource.meta, "reserved": reserved},
        )

    # -- operations -------------------------------------------------------
    def stop(self, resource: Resource) -> ActionResult:
        try:
            clients = self._clients(resource.region)
            if resource.kind == Kind.EC2:
                clients["ec2"].stop_instances(InstanceIds=[resource.id])
            elif resource.kind == Kind.ECS_SERVICE:
                self._stop_ecs(clients, resource)
            elif resource.kind == Kind.LAMBDA:
                self._stop_lambda(clients, resource)
            else:
                return ActionResult.failure(f"Unsupported kind: {resource.kind}")
        except (ClientError, BotoCoreError, KeyError) as exc:
            return ActionResult.failure(str(exc))
        return ActionResult.success("stopped")

    def start(self, resource: Resource) -> ActionResult:
        saved = (self._state.get(resource.key) or {}).get("data", {})
        try:
            clients = self._clients(resource.region)
            if resource.kind == Kind.EC2:
                self._start_ec2(clients, resource)
            elif resource.kind == Kind.ECS_SERVICE:
                self._start_ecs(clients, resource, saved)
            elif resource.kind == Kind.LAMBDA:
                self._start_lambda(clients, resource, saved)
            else:
                return ActionResult.failure(f"Unsupported kind: {resource.kind}")
        except (ClientError, BotoCoreError, KeyError) as exc:
            return ActionResult.failure(str(exc))
        self._state.remove(resource.key)
        return ActionResult.success("started")

    # -- EC2 --------------------------------------------------------------
    def _start_ec2(self, clients: dict[str, Any], resource: Resource) -> None:
        ec2 = clients["ec2"]
        info = ec2.describe_instances(InstanceIds=[resource.id])
        state = info["Reservations"][0]["Instances"][0]["State"]["Name"]
        if state == "stopping":
            ec2.get_waiter("instance_stopped").wait(
                InstanceIds=[resource.id], WaiterConfig={"Delay": 5, "MaxAttempts": 60}
            )
            state = "stopped"
        if state == "stopped":
            ec2.start_instances(InstanceIds=[resource.id])

    # -- ECS --------------------------------------------------------------
    def _stop_ecs(self, clients: dict[str, Any], resource: Resource) -> None:
        cluster = resource.meta["cluster"]
        service = resource.meta["service"]
        resource_id = f"service/{cluster}/{service}"
        described = clients["ecs"].describe_services(cluster=cluster, services=[service])
        desired = described["services"][0].get("desiredCount", 0)
        targets = clients["aas"].describe_scalable_targets(
            ServiceNamespace="ecs",
            ResourceIds=[resource_id],
            ScalableDimension="ecs:service:DesiredCount",
        ).get("ScalableTargets", [])
        saved = {
            "desiredCount": desired,
            "autoscaling": [
                {"minCapacity": t["MinCapacity"], "maxCapacity": t["MaxCapacity"]}
                for t in targets
            ],
        }
        if self._state.get(resource.key) is None:
            self._state.put(resource.key, resource.kind, _now(), saved)
        if targets:
            clients["aas"].register_scalable_target(
                ServiceNamespace="ecs",
                ResourceId=resource_id,
                ScalableDimension="ecs:service:DesiredCount",
                MinCapacity=0,
                MaxCapacity=0,
            )
        clients["ecs"].update_service(cluster=cluster, service=service, desiredCount=0)

    def _start_ecs(self, clients: dict[str, Any], resource: Resource,
                   saved: dict[str, Any]) -> None:
        cluster = resource.meta["cluster"]
        service = resource.meta["service"]
        resource_id = f"service/{cluster}/{service}"
        autoscaling = saved.get("autoscaling") or []
        if autoscaling:
            clients["aas"].register_scalable_target(
                ServiceNamespace="ecs",
                ResourceId=resource_id,
                ScalableDimension="ecs:service:DesiredCount",
                MinCapacity=autoscaling[0]["minCapacity"],
                MaxCapacity=autoscaling[0]["maxCapacity"],
            )
        else:
            # No snapshot (for example the stop was done from another PC).
            # If autoscaling is still clamped to max=0, ECS would scale the
            # service back to zero a minute after it starts.
            targets = clients["aas"].describe_scalable_targets(
                ServiceNamespace="ecs",
                ResourceIds=[resource_id],
                ScalableDimension="ecs:service:DesiredCount",
            ).get("ScalableTargets", [])
            if targets and int(targets[0].get("MaxCapacity", 0)) < 1:
                clients["aas"].register_scalable_target(
                    ServiceNamespace="ecs",
                    ResourceId=resource_id,
                    ScalableDimension="ecs:service:DesiredCount",
                    MinCapacity=1,
                    MaxCapacity=1,
                )
        clients["ecs"].update_service(
            cluster=cluster, service=service, desiredCount=saved.get("desiredCount") or 1
        )

    # -- Lambda -----------------------------------------------------------
    def _stop_lambda(self, clients: dict[str, Any], resource: Resource) -> None:
        try:
            current = clients["lambda"].get_function_concurrency(
                FunctionName=resource.name
            ).get("ReservedConcurrentExecutions")
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
                raise
            current = None
        if self._state.get(resource.key) is None:
            self._state.put(resource.key, resource.kind, _now(),
                            {"reservedConcurrentExecutions": current})
        clients["lambda"].put_function_concurrency(
            FunctionName=resource.name, ReservedConcurrentExecutions=0
        )

    def _start_lambda(self, clients: dict[str, Any], resource: Resource,
                      saved: dict[str, Any]) -> None:
        if saved:
            value = saved.get("reservedConcurrentExecutions")
            if value is None:
                clients["lambda"].delete_function_concurrency(FunctionName=resource.name)
            else:
                clients["lambda"].put_function_concurrency(
                    FunctionName=resource.name, ReservedConcurrentExecutions=int(value)
                )
            return
        # No snapshot: only un-pause a function that is currently at 0. A custom
        # positive limit is left untouched.
        try:
            current = clients["lambda"].get_function_concurrency(
                FunctionName=resource.name
            ).get("ReservedConcurrentExecutions")
        except ClientError:
            current = None
        if current == 0:
            clients["lambda"].delete_function_concurrency(FunctionName=resource.name)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
