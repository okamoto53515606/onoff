# onoff

Bulk stop and start development/test servers across **AWS, GCP and Azure** from one small Windows GUI.

Non-engineers can shut down a whole test environment before a holiday without touching a terminal.
Everything onoff needs lives next to `onoff.exe`, so the folder can be copied to another PC.

Site: <https://onoff.okamomedia.tokyo/> (Japanese: <https://onoff.okamomedia.tokyo/jp/>)

## Features

- One list per cloud account, with checkboxes, type, region, live status and a free-form comment per resource
- `Stop selected` / `Start selected` / `Select all`, with a confirmation that summarizes what will be stopped
- Tag filter (`onoff=managed`) enabled by default, a switch to show every resource in the account, and **Tools → Tag filter...** to change the key, the value and the exceptions
- Accounts are managed in **Credentials...**: add, edit or delete one account at a time (fields are prefilled, and **Show secrets** reveals them)
- A loading indicator with elapsed seconds; listing errors are reported instead of silently showing an empty list
- Pre-stop snapshots: ECS min/max capacity, Lambda reserved concurrency and App Service state are restored on start; Cloud Run uses the ingress declared per service (see below), so any PC can start it
- Status is verified again after every action; results are written to `logs/onoff-YYYYMMDD.log`

![onoff main window](docs/screenshot/gui-aws.png)

## Who does what

| Role | Work |
|---|---|
| **Administrator** (engineer) | Create least-privilege credentials per cloud, add them in **Credentials...**, then hand the configured folder to end users |
| **End user** (non-engineer) | Run `onoff.exe`, enter the master password, pick an account, tick resources, press **Stop selected** / **Start selected** |

No cloud CLI and no WSL are required on either machine.

## For administrators: create the credentials

onoff stores everything it needs in `onoff_data\vault.dat` (Argon2id + AES-GCM, unlocked with a
master password). Create one credential per cloud, then add it with **Credentials...**.

### AWS

Create a dedicated IAM user with only the actions onoff uses:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "ec2:DescribeInstances", "ec2:DescribeRegions",
      "ec2:StopInstances", "ec2:StartInstances",
      "ecs:ListClusters", "ecs:DescribeClusters", "ecs:ListServices",
      "ecs:DescribeServices", "ecs:UpdateService",
      "lambda:ListFunctions", "lambda:GetFunctionConcurrency",
      "lambda:PutFunctionConcurrency", "lambda:DeleteFunctionConcurrency",
      "application-autoscaling:DescribeScalableTargets",
      "application-autoscaling:RegisterScalableTarget",
      "tag:GetResources", "sts:GetCallerIdentity"
    ],
    "Resource": "*"
  }]
}
```

```bash
aws iam create-user --user-name onoff
aws iam put-user-policy --user-name onoff --policy-name onoff \
  --policy-document file://onoff-policy.json
aws iam create-access-key --user-name onoff
```

In the dialog choose **aws**, enter an account label (for example `onoff-test`), the access key ID and
the secret. Add a second account if you want two AWS accounts side by side.

![AWS credentials](docs/screenshot/setting_aws1.png)

### GCP

```bash
PROJECT=<your-project-id>
SA_NAME=sa-onoff            # 6-30 characters; "onoff" alone is too short
SA=${SA_NAME}@${PROJECT}.iam.gserviceaccount.com

gcloud services enable compute.googleapis.com run.googleapis.com \
  appengine.googleapis.com container.googleapis.com \
  cloudfunctions.googleapis.com --project "$PROJECT"

gcloud iam service-accounts create "$SA_NAME" --project "$PROJECT"

for ROLE in roles/viewer roles/compute.instanceAdmin.v1 roles/run.admin \
            roles/appengine.appAdmin roles/container.admin \
            roles/cloudfunctions.developer; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:$SA" --role="$ROLE" --quiet
done

# Cloud Run and Cloud Functions validate the runtime service account on every
# update (each update rolls a new revision), so onoff must be allowed to act
# as it.
COMPUTE_SA=$(gcloud compute project-info describe --project "$PROJECT" \
  --format="value(defaultServiceAccount)")
gcloud iam service-accounts add-iam-policy-binding "$COMPUTE_SA" \
  --member="serviceAccount:$SA" --role=roles/iam.serviceAccountUser --quiet

# Services and functions that run as a custom service account need the same
# binding, otherwise stopping them fails with
# "Permission 'iam.serviceAccounts.actAs' denied".
# List them, then repeat the command above for each service account shown:
#   gcloud run services list --project "$PROJECT" \
#     --format="table(name, spec.template.spec.serviceAccountName)"
#   gcloud functions list --project "$PROJECT" --regions=- \
#     --format="table(name, region, environment)"
#   gcloud functions describe NAME --gen2 --region=REGION \
#     --format="value(serviceConfig.serviceAccountEmail)"

gcloud iam service-accounts keys create onoff-gcp.json --iam-account="$SA"
```

Paste the whole block into bash (the backslashes continue the lines). Notes:

- Service account IDs must be **6-30 characters**. `onoff` is 5, so use `sa-onoff`.
- **App Engine is optional.** If the project has no App Engine application, onoff skips it silently (the App Engine API does not need to be enabled).
- **Cloud Run needs `iam.serviceAccounts.actAs` on each runtime service account** (not only the default Compute Engine one). If it is missing, stopping a service fails with `Permission 'iam.serviceAccounts.actAs' denied`; the dialog prints the exact `gcloud` command to run.
- **Cloud Functions (2nd gen) need the same `actAs`, plus `cloudfunctions.functions.update`** (`roles/cloudfunctions.developer`). onoff stops a 2nd gen function through the Cloud Functions API, because the Cloud Run API refuses to modify the service Cloud Functions owns. Both hints are printed by the dialog when the permission is missing.
- If the account can only read some services (for example VMs only), onoff lists what it can and writes the reason for the rest to `logs\onoff-YYYYMMDD.log` instead of blocking with a dialog.

In the dialog choose **gcp** and paste the JSON key. The account name is taken from `project_id`
automatically.

![GCP credentials](docs/screenshot/setting_gcp.png)

> App Engine standard versions with automatic scaling cannot be stopped. Deploy the version with
> `manual_scaling` if you want onoff to stop it. App Engine versions cannot be tagged, so add the
> version ID under **Tools → Tag filter... → Always show resources whose ID contains** to keep it
> visible while the tag filter is on.

### Azure

The account value is the **subscription ID** (`az account show --query id -o tsv`).

```bash
az provider register -n Microsoft.ContainerService
az ad sp create-for-rbac --name onoff --role Contributor \
  --scopes /subscriptions/<subscription-id>
```

The command prints JSON like `{"tenant": "...", "appId": "...", "password": "..."}`.
Choose **azure**, paste that JSON into the dialog (the three fields are filled automatically) and set
the account to the subscription ID. Use a custom role instead of `Contributor` if you want to restrict
it further.

![Azure credentials](docs/screenshot/setting_azure.png)

## Restricted IAM policies (manual targets)

onoff normally discovers resources with List calls. If a policy allows Stop/Start on specific
resources but not the List calls (for example only `ecs:UpdateService` on one service ARN), those
resources never appear in the list. Add them explicitly instead.

**Tools → Manual targets...**: pick the provider, pick the account (or leave
`(any account)`), pick the type, fill in the fields and press **Add**. Press **Save**, then
**Reload** on the main window.

- Choosing an account limits the entry to that one AWS account label, GCP project or Azure
  subscription. With three AWS accounts A, B and C, an entry for `C` appears only while `C` is
  selected; `(any account)` adds it to all of them.
- Entries can be edited (**Update selected**) or removed from the same dialog.
- **Open targets.json** is there for bulk edits; the dialog and the file describe the same data.
- Manual entries are **never hidden by the tag filter** — you named them yourself.
- onoff reads their real state with the per-resource call the policy usually still allows:
  `DescribeServices` (ECS), `DescribeInstances` (EC2) and `GetFunctionConcurrency` (Lambda), so the
  status shows `desired=1`, `running`, `paused (concurrency=0)` and so on. It stays
  **manual (state not verified)** only when even that call is denied; the reason and the region it
  was checked in are then written to `logs\onoff-YYYYMMDD.log` and the status line says
  `Loaded with N warning(s)`. A region that does not match the resource is the usual cause.
  GCP and Azure manual targets are listed as not verified because their providers have no
  per-resource state call here yet.
- The region field starts with the region the account's other entries use, otherwise the region the
  AWS SDK resolves for this machine.
- Stop/Start uses the same permission checks as discovered resources, so a policy with only the
  action permissions works.

![Manual targets](docs/screenshot/manual_targets.png)

| Provider | kind | Required fields |
|---|---|---|
| AWS | `ecs-service` | `cluster`, `service`, `region` |
| AWS | `ec2` | `instance_id`, `region` |
| AWS | `lambda` | `name`, `region` |
| GCP | `gce` | `name`, `zone` |
| GCP | `cloud-run` | `name`, `region` |
| GCP | `gae` | `service`, `version` |
| GCP | `gke-node-pool` | `cluster`, `pool`, `location` |
| Azure | `azure-vm` / `aks` / `container-app` / `web-app` | `name`, `resource_group` |

The same data in `onoff_data\targets.json` (the optional `account` key is what limits an entry to
one account):

```json
{
  "aws": [
    {"kind": "ecs-service", "account": "C", "cluster": "test1-ecs",
     "service": "test1-ecs", "region": "ap-northeast-1"}
  ],
  "gcp": [],
  "azure": []
}
```

`targets.json` is plain text, so an administrator can prepare it once and copy it together with the
folder — no master password needed to review it.

A minimal ECS-only policy looks like this. Note that the Application Auto Scaling actions need
`Resource: "*"` (AWS does not support resource-level permissions for them):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["ecs:UpdateService", "ecs:DescribeServices"],
      "Resource": "arn:aws:ecs:ap-northeast-1:123456789012:service/test1-ecs/test1-ecs"
    },
    {
      "Effect": "Allow",
      "Action": [
        "application-autoscaling:RegisterScalableTarget",
        "application-autoscaling:DescribeScalableTargets",
        "application-autoscaling:DescribeScalingPolicies"
      ],
      "Resource": "*"
    }
  ]
}
```

When a section cannot be listed (missing permission), onoff keeps whatever it could read and writes
the reason to `logs\onoff-YYYYMMDD.log`; the status bar shows the number of warnings.

## Package and distribute

1. Configure all accounts on the administrator's machine and check that **Reload** lists the expected
   resources.
2. Copy the extracted `onoff\` folder (`onoff.exe`, `_internal\`, `resources\`, `LICENSE`, and
   `onoff_data\`).
3. Send the **master password separately** (password manager, not in the same archive). The vault in
   `onoff_data\vault.dat` is encrypted with it.
4. Do not ship `logs\` or any test files.

> **Security note:** anyone who has both the folder and the master password can stop and start every
> tagged resource. Use a dedicated least-privilege account per cloud, rotate the keys when staff
> change, and keep the folder off shared drives. To require each user to enter their own credentials
> instead, distribute the folder without `onoff_data\` and let them add accounts with
> **Credentials...**.

## For end users

1. Run `onoff.exe` (SmartScreen may warn on first launch: **More info** → **Run anyway**)
2. Enter the master password you received
3. Pick an account in the dropdown — the resource list loads only after you choose one
4. Tick resources (or **Select all**) and press **Stop selected** / **Start selected**
5. The status column and `logs\onoff-YYYYMMDD.log` show the result

Configuration is created on first run in `onoff_data\config.json` (tag filter and, optionally, known
account labels).

### Windows SmartScreen warning

onoff is **not code-signed**, so the first launch may show this warning (the wording follows the
Windows display language; the screenshot below is Japanese):

![Windows SmartScreen warning](docs/screenshot/smartscreen.png)

1. Click **More info** (詳細情報)
2. Click **Run anyway** (実行)
3. The prompt does not appear again for the same file

If you prefer not to trust a downloaded exe, build onoff from source with `uv run python build.py`.

## Screens

### Unlock

![Master password prompt](docs/screenshot/start.png)

### Stopping a whole environment

Select an account, tick the resources (or **Select all**) and press **Stop selected**. A preflight
dialog summarizes what will be stopped.

![AWS stop confirmation](docs/screenshot/aws_stop_confirm.png)

Cloud Run and GKE are stopped the same way:

![GCP stop confirmation](docs/screenshot/gcp_stop_confirm.png)

Long operations (AKS, GKE, EC2) keep running in the background. The status bar shows a spinner and the
elapsed seconds while the list stays responsive.

![Starting a Compute Engine VM](docs/screenshot/gce_starting.png)

### Tag filter

Only resources tagged `onoff=managed` are shown by default. Clear **Only tagged** to see every
resource in the account (useful when some resources cannot carry tags).

| Setting | Default | Behaviour |
|---|---|---|
| Filter | on | `require_tag: true` |
| Key | `onoff` | AWS/Azure tag key, GCP label key |
| Value | `managed` | exact match, case-sensitive; other tags may coexist |
| Always show | empty | IDs containing one of these strings bypass the filter |

The tag is read from EC2 / ECS service / Lambda tags, GCE / Cloud Run / App Engine labels and Azure
resource tags. Resources without the tag are hidden, so tagging is the guardrail that keeps unrelated
resources out of reach. The header checkbox applies until the window closes; **Tools → Tag filter...**
saves a new default.

![GCP list without the tag filter](docs/screenshot/gcp_no_filter.png)

**Tools → Tag filter...** changes the key, the value and the exceptions for the whole application:
resources whose ID contains one of the listed strings are always shown, even with the filter on.
This is how App Engine versions stay visible, since they cannot carry labels.

![Tag filter settings](docs/screenshot/tag_filter.png)

### Menus

- **File → Change master password...** re-encrypts the vault with a new password; **File → Exit** closes
  the window.
- **Tools → Credentials...** adds, edits or deletes an account (the same dialog as the button above).
- **Tools → Manual targets...** adds resources that the policy does not allow onoff to list.
- **Tools → Tag filter...** changes the tag filter described above.

## Supported resources

| Cloud | Resource | Stop | Start / restore |
|---|---|---|---|
| AWS | EC2 instance | `stop-instances` | `start-instances` |
| AWS | ECS service (Fargate) | suspend autoscaling, `desiredCount=0` | restore desired/min/max |
| AWS | Lambda function | reserved concurrency `0` | restore previous value (or unset) |
| GCP | Compute Engine VM | `instances stop` | `instances start` |
| GCP | Cloud Run service | ingress `INTERNAL_ONLY` | the declared Start ingress, otherwise `Internal+LB` |
| GCP | Cloud Functions (2nd gen) | ingress `ALLOW_INTERNAL_ONLY` | the declared Start ingress (mapped to `ALLOW_*`) |
| GCP | App Engine version | `app versions stop` | `app versions start` |
| GCP | GKE node pool | resize to 0 nodes | restore node count |
| Azure | Virtual machine | `vm deallocate` | `vm start` |
| Azure | AKS cluster | `aks stop` | `aks start` |
| Azure | Container App | deactivate revisions | activate the same revisions |
| Azure | Web App | `webapp stop` | `webapp start` |

### Starting resources that were already stopped

When Start runs **without a pre-stop snapshot** (for example the stop was made on another PC, or the
resource was already stopped before onoff knew about it), onoff applies these defaults:

| Resource | Behaviour |
|---|---|
| EC2 / Azure VM / Web App / AKS / App Engine | Starts or resumes normally |
| Lambda | If reserved concurrency is `0`, the limit is removed so the function runs. A positive custom limit is left unchanged. When a snapshot exists, the previous value is restored, so a function that was already paused stays paused |
| ECS service (autoscaling clamped at 0) | Sets the scalable target to **min 1 / max 1** and desired `1` (smallest possible start). With a snapshot, the saved desired/min/max is restored |
| GKE node pool | Scales to the saved count, otherwise **1 node** |
| Cloud Run | Applies the ingress declared for that service; without a declaration it uses the default, `Internal+LB` |
| Cloud Functions (2nd gen) | Same declaration, mapped to `serviceConfig.ingressSettings` |
| Container App | Activates the revisions recorded by Stop; if none were recorded and none are active, there is nothing to activate |

### Cloud Run: what Start applies

Stopping a Cloud Run service (or a 2nd gen function) cuts its ingress. Start puts back the ingress
declared for that service in the list's **Start ingress** column — double-click the column to
change it.

![Start ingress column](docs/screenshot/start_ingress.png)

![Start ingress dialog](docs/screenshot/start_ingress_dialog.png)

- Rows that use the default read `Internal+LB (default)`.
- The default is `gcp.default_cloudrun_ingress` in `onoff_data\config.json`:
  `{ "gcp": { "default_cloudrun_ingress": "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER" } }`.
  The choices are `INGRESS_TRAFFIC_ALL` (Public), `INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER`
  (Internal+LB) and `INGRESS_TRAFFIC_INTERNAL_ONLY` (Internal).
- The declarations are kept in `onoff_data\ingress.json` next to `targets.json`, so copying the
  folder to another PC carries them along.
- Nothing about a stop is remembered: whichever PC stopped the service, any other PC can start it
  again with the same result.

### Caveats

- **RDS** (auto-starts after 7 days), **API Gateway / ALB / NLB / NAT Gateway / Elastic Beanstalk**, **Cloud SQL**, **Azure SQL / Cosmos DB** cannot be stopped and are not listed.
- Stopping a **Web App** does not stop billing for its App Service Plan; it is a partial stop.
- **App Engine**: only manually scaled versions can be stopped. Versions with automatic scaling reject `versions stop`, so onoff reports them as "cannot stop". App Engine versions cannot be tagged, so add the version ID under **Tools → Tag filter... → Always show resources whose ID contains** to keep it visible while the tag filter is on.
- Lambda has no native "pause": reserved concurrency `0` rejects every invocation. The status is read live with `GetFunctionConcurrency`, so a function paused from another PC also shows as paused; without `lambda:GetFunctionConcurrency` the call fails and the function is shown as active (the reason goes to the log).
- Cloud Run rejects `max-instances=0`, so onoff sets ingress to `internal` instead.
- **Cloud Run and 2nd gen functions keep no stop snapshot**: Start applies the ingress declared per service (see *Cloud Run: what Start applies*). A service that really is internal-only has to be declared as `Internal`, otherwise Start moves it to the default.
- onoff does **not** change the minimum instance count of a Cloud Run service: a service with `min instances >= 1` keeps one instance running (and billed) even while stopped by ingress.
- Cloud Run validates the runtime service account on every update. Grant `roles/iam.serviceAccountUser` on that service account to the onoff service account; without it stopping fails with `Permission 'iam.serviceAccounts.actAs' denied`.
- **Cloud Functions (2nd gen)** functions are served by a Cloud Run service that Cloud Functions owns. That service cannot be patched through the Cloud Run API (`409 Revision named ... with different configuration already exists` whatever the body is), so onoff updates `serviceConfig.ingressSettings` on the function itself instead. This needs `cloudfunctions.functions.update` and the same `actAs` as Cloud Run. Every ingress change rolls a new revision, so a stop/start round trip leaves two extra revisions behind. The next function deploy overwrites the change, and disabling the function is the cleaner stop.
- GKE: only node pools are scaled; cluster management keeps billing.
- Stopping is not a complete security control. Combine it with security-group / firewall restrictions and removing public endpoints.

## Safety

- The tag filter is the main guardrail: only resources tagged `onoff=managed` are shown by default
- Some resources cannot carry tags (App Engine versions): add their ID under **Tools → Tag filter...** so they stay visible
- Every action shows a preflight confirmation with counts per resource type
- Comments are stored in `onoff_data/comments.json`, restore snapshots in `onoff_data/state.json`, and the declared Cloud Run Start ingress in `onoff_data/ingress.json`
- Snapshots are keyed by the account label, so two labels that point at the same AWS account keep their own copy (the live status is unaffected)
- Nothing is written to `%APPDATA%`

## Build from source

```powershell
uv sync
uv run python -m onoff          # run from source
uv run python build.py          # build onoff.exe and onoff-x.y.z.zip
```

## License

MIT
