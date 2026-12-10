onoff 1.0.2 — portable Windows GUI to stop and start AWS / GCP / Azure test resources in bulk.

Fixed
- Lambda functions now show their real state. The status used to come from a local snapshot, so the same AWS account registered under two labels (for example aws1 and aws2) showed a paused function as active. onoff now asks Lambda for the reserved concurrency, so functions paused outside onoff are shown as paused too. `lambda:GetFunctionConcurrency` is required; without it the function is shown as active and the reason is written to `logs\onoff-YYYYMMDD.log`.

Included from 1.0.1
- Tools menu with Credentials..., Manual targets... and Tag filter...
- Manual targets: when a policy allows Stop/Start but not the List calls, resources can be registered from a dialog. Each entry covers one account (AWS profile, GCP project or Azure subscription) or every account.
- Tag filter dialog: change the tag key, the tag value and the list of IDs that are always shown. Defaults stay `onoff=managed` with no exceptions.
- Cloud Run: a missing `iam.serviceAccounts.actAs` permission is reported together with the exact `gcloud` command that grants it.
- GCP: a project without an App Engine application no longer reports an error, and listing problems are written to the log and summarised in the status bar instead of blocking with a dialog.

Download `onoff-1.0.2.zip`, extract it anywhere and run `onoff.exe`. Credentials are stored in `onoff_data\vault.dat` next to the exe and unlocked with a master password; nothing is written to %APPDATA%.
