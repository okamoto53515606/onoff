# onoff

Bulk stop and start development/test servers across **AWS, GCP and Azure** from one small Windows GUI.

Non-engineers can shut down a whole test environment before a holiday without touching a terminal.
Everything onoff needs lives next to `onoff.exe`, so the folder can be copied to another PC.

## Features

- One list per cloud account, with checkboxes, type, region, live status and a free-form comment per resource
- `Stop selected` / `Start selected` / `Select all`, with a confirmation that summarizes what will be stopped
- Tag filter (`onoff=managed`) enabled by default, and a switch to show every resource in the account
- Accounts are managed in **Credentials...**: add, edit or delete one account at a time (fields are prefilled, and **Show secrets** reveals them)
- A loading indicator with elapsed seconds; listing errors are reported instead of silently showing an empty list
- Pre-stop snapshots: ECS min/max capacity, Lambda reserved concurrency, Cloud Run ingress and App Service state are restored on start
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
  appengine.googleapis.com container.googleapis.com --project "$PROJECT"

gcloud iam service-accounts create "$SA_NAME" --project "$PROJECT"

for ROLE in roles/viewer roles/compute.instanceAdmin.v1 roles/run.admin \
            roles/appengine.appAdmin roles/container.admin; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:$SA" --role="$ROLE" --quiet
done

# Cloud Run updates validate the runtime service account
COMPUTE_SA=$(gcloud compute project-info describe --project "$PROJECT" \
  --format="value(defaultServiceAccount)")
gcloud iam service-accounts add-iam-policy-binding "$COMPUTE_SA" \
  --member="serviceAccount:$SA" --role=roles/iam.serviceAccountUser --quiet

gcloud iam service-accounts keys create onoff-gcp.json --iam-account="$SA"
```

Paste the whole block into bash (the backslashes continue the lines). Notes:

- Service account IDs must be **6-30 characters**. `onoff` is 5, so use `sa-onoff`.
- **App Engine is optional.** If the project has no App Engine application, onoff skips it silently (the App Engine API does not need to be enabled).
- If the account can only read some services (for example VMs only), onoff lists what it can and writes the reason for the rest to `logs\onoff-YYYYMMDD.log` instead of blocking with a dialog.

In the dialog choose **gcp** and paste the JSON key. The account name is taken from `project_id`
automatically.

![GCP credentials](docs/screenshot/setting_gcp.png)

> App Engine standard versions with automatic scaling cannot be stopped. Deploy the version with
> `manual_scaling` if you want onoff to stop it. App Engine versions cannot be tagged, so add the
> version ID to `filter.always_include` in `onoff_data\config.json` to keep it visible while the tag
> filter is on.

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

![Stopping Azure resources](docs/screenshot/azure_stopping.png)

### Tag filter

Only resources tagged `onoff=managed` are shown by default. Clear **Only tagged** to see every
resource in the account (useful when some resources cannot carry tags).

![GCP list without the tag filter](docs/screenshot/gcp_no_filter.png)

### Master password

**File → Change master password...** re-encrypts the vault with a new password.

![File menu](docs/screenshot/file_menu.png)

## Supported resources

| Cloud | Resource | Stop | Start / restore |
|---|---|---|---|
| AWS | EC2 instance | `stop-instances` | `start-instances` |
| AWS | ECS service (Fargate) | suspend autoscaling, `desiredCount=0` | restore desired/min/max |
| AWS | Lambda function | reserved concurrency `0` | restore previous value (or unset) |
| GCP | Compute Engine VM | `instances stop` | `instances start` |
| GCP | Cloud Run service | `--ingress=internal --min-instances=0` | restore ingress / min instances |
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
| Cloud Run | Restores the saved ingress; without a snapshot the current ingress is kept, so an internal service never becomes public just because Start was pressed |
| Container App | Activates the revisions recorded by Stop; if none were recorded and none are active, there is nothing to activate |

### Caveats

- **RDS** (auto-starts after 7 days), **API Gateway / ALB / NLB / NAT Gateway / Elastic Beanstalk**, **Cloud SQL**, **Azure SQL / Cosmos DB** cannot be stopped and are not listed.
- Stopping a **Web App** does not stop billing for its App Service Plan; it is a partial stop.
- **App Engine**: only manually scaled versions can be stopped. Versions with automatic scaling reject `versions stop`, so onoff reports them as "cannot stop". App Engine versions cannot be tagged, so add the version ID to `filter.always_include` in `config.json` to keep it visible while the tag filter is on.
- Lambda has no native "pause": reserved concurrency `0` rejects every invocation.
- Cloud Run rejects `max-instances=0`, so onoff sets ingress to `internal` instead.
- GKE: only node pools are scaled; cluster management keeps billing.
- Stopping is not a complete security control. Combine it with security-group / firewall restrictions and removing public endpoints.

## Safety

- The tag filter is the main guardrail: only resources tagged `onoff=managed` are shown by default
- Some resources cannot carry tags (App Engine versions): list their ID in `filter.always_include` inside `onoff_data/config.json`
- Every action shows a preflight confirmation with counts per resource type
- Comments are stored in `onoff_data/comments.json`; restore snapshots in `onoff_data/state.json`
- Nothing is written to `%APPDATA%`

## Build from source

```powershell
uv sync
uv run python -m onoff          # run from source
uv run python build.py          # build onoff.exe and onoff-x.y.z.zip
```

## License

MIT
