"""Dialogs for the portable backend (master password and credentials)."""

from __future__ import annotations

import json
import os
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from onoff import ingress, targets
from onoff.credentials import (
    CredentialStore,
    discover_azure_subscriptions,
    is_subscription_id,
    parse_gcp_service_account,
)
from onoff.models import KIND_LABELS
from onoff.settings import FilterSettings


class PasswordDialog(simpledialog.Dialog):
    """Ask for a master password (optionally with confirmation)."""

    def __init__(self, parent: tk.Misc, title: str, confirm: bool = False) -> None:
        self._confirm = confirm
        super().__init__(parent, title)

    def body(self, master: tk.Frame) -> tk.Entry:
        ttk.Label(master, text="Master password").grid(row=0, column=0, sticky="w", pady=4)
        self._password = ttk.Entry(master, show="*", width=36)
        self._password.grid(row=0, column=1, pady=4)
        if self._confirm:
            ttk.Label(master, text="Confirm").grid(row=1, column=0, sticky="w", pady=4)
            self._confirmation = ttk.Entry(master, show="*", width=36)
            self._confirmation.grid(row=1, column=1, pady=4)
        return self._password

    def validate(self) -> bool:
        value = self._password.get()
        if len(value) < 8:
            messagebox.showerror("onoff", "Use at least 8 characters.", parent=self)
            return False
        if self._confirm and value != self._confirmation.get():
            messagebox.showerror("onoff", "The passwords do not match.", parent=self)
            return False
        return True

    def apply(self) -> None:
        self.result = self._password.get()


def ask_password(parent: tk.Misc, title: str, confirm: bool = False) -> str | None:
    dialog = PasswordDialog(parent, title, confirm)
    return dialog.result


class CredentialsDialog(tk.Toplevel):
    """Add, edit or delete the credentials of one account."""

    PROVIDERS = ("aws", "gcp", "azure")

    def __init__(self, parent: tk.Misc, store: CredentialStore,
                 aws_profile: str, gcp_project: str, azure_subscription: str) -> None:
        super().__init__(parent)
        self.title("Credentials")
        self.transient(parent)
        self.resizable(False, False)
        self.changed = False
        self._store = store
        self._defaults = {
            "aws": aws_profile,
            "gcp": gcp_project,
            "azure": azure_subscription,
        }
        self._accounts: dict[str, list[str]] = {p: [] for p in self.PROVIDERS}
        for key in store.accounts():
            provider, _, account = key.partition(":")
            if provider in self._accounts and account:
                self._accounts[provider].append(account)

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        header = ttk.Frame(frame)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="Provider").pack(side="left")
        self.provider_var = tk.StringVar(value="aws")
        provider_box = ttk.Combobox(
            header, textvariable=self.provider_var, state="readonly",
            values=list(self.PROVIDERS), width=8,
        )
        provider_box.pack(side="left", padx=(6, 16))
        provider_box.bind("<<ComboboxSelected>>", lambda _e: self._switch_provider())

        ttk.Label(header, text="Account").pack(side="left")
        self.account_var = tk.StringVar(value="")
        self.account_box = ttk.Combobox(
            header, textvariable=self.account_var, width=46,
            values=self._accounts["aws"],
        )
        self.account_box.pack(side="left", padx=6)
        self.account_box.bind("<<ComboboxSelected>>", lambda _e: self._load_existing())
        self.account_box.bind("<FocusOut>", lambda _e: self._load_existing())

        self.stored_var = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self.stored_var, foreground="#555555").pack(
            fill="x", pady=(0, 6)
        )

        self.body = ttk.Frame(frame)
        self.body.pack(fill="both", expand=True)
        self.aws_frame = self._build_aws(self.body)
        self.gcp_frame = self._build_gcp(self.body)
        self.azure_frame = self._build_azure(self.body)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Save", command=self._save).pack(side="right")
        self.delete_btn = ttk.Button(buttons, text="Delete", command=self._delete)
        self.delete_btn.pack(side="right", padx=6)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right")

        self._switch_provider()
        self.grab_set()

    # -- field groups -----------------------------------------------------
    def _build_aws(self, parent: ttk.Frame) -> ttk.Frame:
        frame = ttk.Frame(parent)
        self.aws_key = self._field(frame, 0, "Access key ID")
        self.aws_secret = self._field(frame, 1, "Secret access key", show="*")
        self.aws_token = self._field(frame, 2, "Session token (optional)")
        self.aws_hint = ttk.Label(frame, text="", foreground="#555555")
        self.aws_hint.grid(row=3, column=1, sticky="w")
        self.show_secrets = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            frame, text="Show secrets", variable=self.show_secrets,
            command=self._toggle_secrets,
        ).grid(row=4, column=1, sticky="w", pady=(2, 0))
        return frame

    def _build_gcp(self, parent: ttk.Frame) -> ttk.Frame:
        frame = ttk.Frame(parent)
        ttk.Label(frame, text="Service account JSON").grid(row=0, column=0, sticky="nw", pady=4)
        self.gcp_json = tk.Text(frame, width=64, height=10, wrap="none")
        self.gcp_json.grid(row=0, column=1, pady=4)
        self.gcp_hint = ttk.Label(frame, text="", foreground="#555555")
        self.gcp_hint.grid(row=1, column=1, sticky="w")
        return frame

    def _build_azure(self, parent: ttk.Frame) -> ttk.Frame:
        frame = ttk.Frame(parent)
        ttk.Label(frame, text="Paste service principal JSON (optional)").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.az_json = tk.Text(frame, width=64, height=5, wrap="none")
        self.az_json.grid(row=1, column=0, columnspan=2, pady=(2, 6))
        self.az_tenant = self._field(frame, 2, "Tenant ID")
        self.az_client = self._field(frame, 3, "Client ID")
        self.az_secret = self._field(frame, 4, "Client secret", show="*")
        self.az_hint = ttk.Label(frame, text="", foreground="#555555")
        self.az_hint.grid(row=5, column=1, sticky="w")
        ttk.Label(
            frame,
            text=("Account = subscription ID.\n"
                  "Create a service principal with: az ad sp create-for-rbac "
                  "--name onoff --role Contributor --scopes /subscriptions/<id>\n"
                  "Paste the JSON output, or fill the three fields manually."),
            foreground="#777777",
            justify="left",
            wraplength=520,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(2, 0))
        return frame

    def _field(self, parent: ttk.Frame, row: int, label: str,
               show: str | None = None) -> ttk.Entry:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        entry = ttk.Entry(parent, width=56, show=show or "")
        entry.grid(row=row, column=1, pady=4)
        return entry

    # -- state ------------------------------------------------------------
    def _current(self) -> dict | None:
        account = self.account_var.get().strip()
        if not account:
            return None
        return self._store.get(self.provider_var.get(), account)

    def _switch_provider(self) -> None:
        provider = self.provider_var.get()
        for frame in (self.aws_frame, self.gcp_frame, self.azure_frame):
            frame.pack_forget()
        {"aws": self.aws_frame, "gcp": self.gcp_frame,
         "azure": self.azure_frame}[provider].pack(fill="both", expand=True)

        values = list(dict.fromkeys(self._accounts[provider] + [self._defaults[provider]]))
        values = [v for v in values if v]
        self.account_box["values"] = values
        self.account_var.set("")
        self._clear_fields()
        self._load_existing()

    def _toggle_secrets(self) -> None:
        show = "" if self.show_secrets.get() else "*"
        self.aws_secret.configure(show=show)
        self.az_secret.configure(show=show)

    def _clear_fields(self) -> None:
        for entry in (self.aws_key, self.aws_secret, self.aws_token,
                      self.az_tenant, self.az_client, self.az_secret):
            entry.delete(0, "end")
        self.gcp_json.delete("1.0", "end")
        self.az_json.delete("1.0", "end")
        self.aws_hint.configure(text="")
        self.gcp_hint.configure(text="")
        self.az_hint.configure(text="")

    def _load_existing(self) -> None:
        existing = self._current()
        if not existing:
            self.stored_var.set("No stored credentials for this account.")
            self.delete_btn.configure(state="disabled")
            return
        self.delete_btn.configure(state="normal")
        provider = self.provider_var.get()
        if provider == "aws":
            self.aws_key.delete(0, "end")
            self.aws_key.insert(0, existing.get("access_key_id", ""))
            self.aws_secret.delete(0, "end")
            self.aws_secret.insert(0, existing.get("secret_access_key", ""))
            self.aws_token.delete(0, "end")
            self.aws_token.insert(0, existing.get("session_token", ""))
            self.aws_hint.configure(text="Stored. Edit any field and press Save.")
            self.stored_var.set(f"Stored access key: {existing.get('access_key_id', '')}")
        elif provider == "gcp":
            self.gcp_hint.configure(
                text=("Stored key for " + existing.get("client_email", "")
                      + ". Paste a new JSON key to replace it.")
            )
            self.stored_var.set(f"Stored service account: {existing.get('client_email', '')}")
        else:
            self.az_json.delete("1.0", "end")
            self.az_tenant.delete(0, "end")
            self.az_tenant.insert(0, existing.get("tenant_id", ""))
            self.az_client.delete(0, "end")
            self.az_client.insert(0, existing.get("client_id", ""))
            self.az_secret.delete(0, "end")
            self.az_secret.insert(0, existing.get("client_secret", ""))
            self.az_hint.configure(text="Stored. Edit any field and press Save.")
            self.stored_var.set(f"Stored client id: {existing.get('client_id', '')}")

    # -- actions ----------------------------------------------------------
    def _save(self) -> None:
        provider = self.provider_var.get()
        account = self.account_var.get().strip()
        existing = self._current() or {}
        try:
            if provider == "aws":
                values = {
                    "access_key_id": self.aws_key.get().strip(),
                    "secret_access_key": self.aws_secret.get().strip()
                    or existing.get("secret_access_key", ""),
                    "session_token": self.aws_token.get().strip(),
                }
            elif provider == "gcp":
                text = self.gcp_json.get("1.0", "end").strip()
                if not text:
                    if existing:
                        messagebox.showinfo(
                            "onoff", "Paste a new service account key to replace the stored one.",
                            parent=self,
                        )
                    else:
                        messagebox.showerror("onoff", "Paste a service account JSON key.", parent=self)
                    return
                values = parse_gcp_service_account(text)
                account = values.get("project_id") or account
            else:
                text = self.az_json.get("1.0", "end").strip()
                data: dict = {}
                if text:
                    try:
                        data = json.loads(text)
                    except json.JSONDecodeError:
                        messagebox.showerror("onoff", "The JSON is not valid.", parent=self)
                        return
                values = {
                    "tenant_id": (data.get("tenant") or data.get("tenantId")
                                  or self.az_tenant.get()).strip(),
                    "client_id": (data.get("appId") or data.get("clientId")
                                  or self.az_client.get()).strip(),
                    "client_secret": (data.get("password") or data.get("clientSecret")
                                      or self.az_secret.get()).strip()
                    or existing.get("client_secret", ""),
                }
                if not is_subscription_id(account):
                    try:
                        subscriptions = discover_azure_subscriptions(
                            values["tenant_id"], values["client_id"], values["client_secret"]
                        )
                    except Exception as exc:  # noqa: BLE001
                        messagebox.showerror(
                            "onoff", f"Could not read the subscription list:\n{exc}", parent=self
                        )
                        return
                    if len(subscriptions) == 1:
                        account = subscriptions[0][0]
                    elif subscriptions:
                        listing = "\n".join(
                            f"  {sid}  ({name})" for sid, name in subscriptions[:10]
                        )
                        messagebox.showinfo(
                            "onoff",
                            "Enter one of these subscription IDs in Account:\n\n" + listing,
                            parent=self,
                        )
                        return
                    else:
                        messagebox.showerror(
                            "onoff",
                            "No subscription is visible to this service principal.",
                            parent=self,
                        )
                        return
                if not is_subscription_id(account):
                    messagebox.showerror(
                        "onoff",
                        "Azure account must be the subscription ID (a GUID).",
                        parent=self,
                    )
                    return
            if not account:
                messagebox.showerror("onoff", "Account is required.", parent=self)
                return
            self._store.set(provider, account, values)
        except ValueError as exc:
            messagebox.showerror("onoff", str(exc), parent=self)
            return
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("onoff", f"Could not save: {exc}", parent=self)
            return
        self.changed = True
        self.destroy()

    def _delete(self) -> None:
        provider = self.provider_var.get()
        account = self.account_var.get().strip()
        if not self._current():
            return
        if not messagebox.askyesno(
            "onoff", f"Delete the stored credentials for {provider} / {account}?", parent=self
        ):
            return
        self._store.delete(provider, account)
        self.changed = True
        self.destroy()


class TargetsDialog(tk.Toplevel):
    """Editor for onoff_data/targets.json, the list of manual targets.

    Accounts whose policy allows Stop/Start but not the List calls never show
    up in the normal listing, so they are added here instead.  Each entry is
    limited to one account, or to every account of the provider.
    """

    PROVIDERS = ("aws", "gcp", "azure")
    ANY = "(any account)"

    def __init__(self, parent: tk.Misc, accounts: dict[str, list[str]]) -> None:
        super().__init__(parent)
        self.title("Manual targets")
        self.transient(parent)
        self.geometry("880x620")
        self.minsize(760, 520)
        self.changed = False
        self._accounts = {p: list(accounts.get(p, [])) for p in self.PROVIDERS}
        self._labels = {kind: KIND_LABELS.get(kind, kind) for kind in targets.FIELD_SPECS}
        self._kinds = {label: kind for kind, label in self._labels.items()}
        self._entries = targets.load_entries()
        self.field_vars: dict[str, tk.StringVar] = {}

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame,
            foreground="#555555",
            wraplength=820,
            text=("Resources added here are shown even when onoff cannot list them, for example "
                  "when a policy allows Stop/Start but not List. Choose an account to limit the "
                  "entry to one AWS profile, GCP project or Azure subscription, or keep "
                  f"\"{self.ANY}\" to apply it everywhere."),
        ).pack(fill="x", pady=(0, 10))

        form = ttk.Frame(frame)
        form.pack(fill="x")

        ttk.Label(form, text="Provider").grid(row=0, column=0, sticky="w")
        self.provider_var = tk.StringVar(value=self.PROVIDERS[0])
        provider_box = ttk.Combobox(form, textvariable=self.provider_var, state="readonly",
                                    values=list(self.PROVIDERS), width=8)
        provider_box.grid(row=0, column=1, sticky="w", padx=(6, 16))
        provider_box.bind("<<ComboboxSelected>>", lambda _e: self._switch_provider())

        ttk.Label(form, text="Account").grid(row=0, column=2, sticky="w")
        self.account_var = tk.StringVar(value=self.ANY)
        self.account_box = ttk.Combobox(form, textvariable=self.account_var,
                                        state="readonly", width=34)
        self.account_box.grid(row=0, column=3, sticky="w", padx=(6, 16))

        ttk.Label(form, text="Type").grid(row=0, column=4, sticky="w")
        self.kind_var = tk.StringVar()
        self.kind_box = ttk.Combobox(form, textvariable=self.kind_var, state="readonly", width=28)
        self.kind_box.grid(row=0, column=5, sticky="w", padx=6)
        self.kind_box.bind("<<ComboboxSelected>>", lambda _e: self._build_fields())

        self.fields = ttk.Frame(frame)
        self.fields.pack(fill="x", pady=(12, 8))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(0, 8))
        ttk.Button(buttons, text="Add", command=self._add).pack(side="left")
        ttk.Button(buttons, text="Update selected", command=self._update).pack(side="left", padx=6)
        ttk.Button(buttons, text="Remove selected", command=self._remove).pack(side="left")
        ttk.Button(buttons, text="Open targets.json", command=self._open_file).pack(
            side="left", padx=24
        )

        columns = ("provider", "account", "kind", "name", "details")
        self.tree = ttk.Treeview(frame, columns=columns, show="headings", height=10,
                                 selectmode="browse")
        headings = {"provider": "Provider", "account": "Account", "kind": "Type",
                    "name": "Name", "details": "Details"}
        widths = {"provider": 70, "account": 190, "kind": 170, "name": 170, "details": 250}
        for column in columns:
            self.tree.heading(column, text=headings[column])
            self.tree.column(column, width=widths[column], anchor="w",
                             stretch=column in ("account", "details"))
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._load_selected())

        bottom = ttk.Frame(frame)
        bottom.pack(fill="x", pady=(10, 0))
        ttk.Button(bottom, text="Save", command=self._save).pack(side="right")
        ttk.Button(bottom, text="Close", command=self.destroy).pack(side="right", padx=6)

        self._switch_provider()
        self.grab_set()

    # -- form -------------------------------------------------------------
    def _current_kind(self) -> str:
        return self._kinds.get(self.kind_var.get(), "")

    def _switch_provider(self) -> None:
        provider = self.provider_var.get()
        self.kind_box["values"] = [self._labels[kind] for kind in targets.PROVIDER_KINDS[provider]]
        self.kind_box.current(0)
        self.account_box["values"] = [self.ANY, *self._accounts.get(provider, [])]
        self.account_var.set(self.ANY)
        self._build_fields()
        self._refresh_tree()

    def _build_fields(self) -> None:
        for child in self.fields.winfo_children():
            child.destroy()
        self.field_vars.clear()
        spec = targets.FIELD_SPECS.get(self._current_kind(), [])
        default_region = self._default_region()
        for index, (key, label, required) in enumerate(spec):
            row, column = divmod(index, 2)
            ttk.Label(self.fields, text=label + (" *" if required else "")).grid(
                row=row, column=column * 2, sticky="w", pady=3
            )
            var = tk.StringVar(value=default_region if key in ("region", "zone") else "")
            ttk.Entry(self.fields, textvariable=var, width=30).grid(
                row=row, column=column * 2 + 1, sticky="w", padx=(6, 20), pady=3
            )
            self.field_vars[key] = var

    def _default_region(self) -> str:
        """Starting value for the region field.

        A region that does not match the resource is the most common mistake:
        the entry then points at nothing and the row stays unverified.  Reuse
        the region this provider's entries already name, otherwise the region
        the AWS SDK resolves for this machine.
        """
        provider = self.provider_var.get()
        seen = [
            str(entry.get("region") or entry.get("zone") or "")
            for entry in self._entries.get(provider, [])
        ]
        seen = [value for value in seen if value]
        if seen:
            return max(set(seen), key=seen.count)
        if provider == "aws":
            try:
                import boto3

                return boto3.session.Session().region_name or ""
            except Exception:  # noqa: BLE001 - a missing default is not an error
                return ""
        return ""

    def _collect(self) -> dict[str, str] | None:
        kind = self._current_kind()
        if not kind:
            return None
        entry: dict[str, str] = {"kind": kind}
        account = self.account_var.get().strip()
        if account and account != self.ANY:
            entry["account"] = account
        for key, label, required in targets.FIELD_SPECS.get(kind, []):
            value = self.field_vars[key].get().strip()
            if required and not value:
                messagebox.showerror("onoff", f"{label} is required.", parent=self)
                return None
            if value:
                entry[key] = value
        return entry

    # -- list -------------------------------------------------------------
    def _refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for provider in self.PROVIDERS:
            known = self._accounts.get(provider, [])
            for index, entry in enumerate(self._entries[provider]):
                account = entry.get("account") or self.ANY
                if entry.get("account") and entry["account"] not in known:
                    account += "  (no credentials)"
                self.tree.insert(
                    "", "end", iid=f"{provider}:{index}",
                    values=(
                        provider,
                        account,
                        self._labels.get(str(entry.get("kind")), entry.get("kind", "")),
                        targets.display_name(entry),
                        targets.describe(entry),
                    ),
                )

    def _selection(self) -> tuple[str, int] | None:
        chosen = self.tree.selection()
        if not chosen:
            return None
        provider, _, index = chosen[0].partition(":")
        try:
            return provider, int(index)
        except ValueError:
            return None

    def _load_selected(self) -> None:
        selection = self._selection()
        if selection is None:
            return
        provider, index = selection
        entry = self._entries[provider][index]
        self.provider_var.set(provider)
        kind = str(entry.get("kind"))
        self.kind_box["values"] = [self._labels[k] for k in targets.PROVIDER_KINDS[provider]]
        self.kind_var.set(self._labels.get(kind, kind))
        self.account_box["values"] = [self.ANY, *self._accounts.get(provider, [])]
        self.account_var.set(entry.get("account") or self.ANY)
        self._build_fields()
        for key, var in self.field_vars.items():
            var.set(str(entry.get(key) or ""))

    # -- actions ----------------------------------------------------------
    def _add(self) -> None:
        entry = self._collect()
        if entry is None:
            return
        provider = self.provider_var.get()
        if entry in self._entries[provider]:
            messagebox.showinfo("onoff", "That target is already in the list.", parent=self)
            return
        self._entries[provider].append(entry)
        self._refresh_tree()

    def _update(self) -> None:
        selection = self._selection()
        if selection is None:
            messagebox.showinfo("onoff", "Select the entry to update first.", parent=self)
            return
        entry = self._collect()
        if entry is None:
            return
        provider, index = selection
        self._entries[provider][index] = entry
        self._refresh_tree()
        self.tree.selection_set(f"{provider}:{index}")

    def _remove(self) -> None:
        selection = self._selection()
        if selection is None:
            messagebox.showinfo("onoff", "Select the entry to remove first.", parent=self)
            return
        provider, index = selection
        del self._entries[provider][index]
        self._refresh_tree()

    def _save(self) -> None:
        try:
            targets.save_entries(self._entries)
        except OSError as exc:
            messagebox.showerror("onoff", f"Could not write targets.json: {exc}", parent=self)
            return
        self.changed = True
        self.destroy()

    def _open_file(self) -> None:
        try:
            targets.save_entries(self._entries)
            os.startfile(str(targets.targets_path()))  # type: ignore[attr-defined]
        except OSError as exc:
            messagebox.showerror("onoff", f"Could not open targets.json: {exc}", parent=self)


class FilterDialog(tk.Toplevel):
    """Tag/label filter shared by every account."""

    def __init__(self, parent: tk.Misc, current: FilterSettings) -> None:
        super().__init__(parent)
        self.title("Tag filter")
        self.transient(parent)
        self.resizable(False, False)
        self.result: FilterSettings | None = None

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        form = ttk.Frame(frame)
        form.pack(fill="x")
        self.require_var = tk.BooleanVar(value=current.require_tag)
        ttk.Checkbutton(
            form, text="Only show resources carrying the tag or label below",
            variable=self.require_var,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        ttk.Label(form, text="Key").grid(row=1, column=0, sticky="w")
        self.key_var = tk.StringVar(value=current.tag_key)
        ttk.Entry(form, textvariable=self.key_var, width=28).grid(
            row=1, column=1, sticky="w", padx=6, pady=3
        )

        ttk.Label(form, text="Value").grid(row=2, column=0, sticky="w")
        self.value_var = tk.StringVar(value=current.tag_value)
        ttk.Entry(form, textvariable=self.value_var, width=28).grid(
            row=2, column=1, sticky="w", padx=6, pady=3
        )

        ttk.Label(
            frame, text="Always show resources whose ID contains (one per line):",
            foreground="#555555",
        ).pack(anchor="w", pady=(12, 4))
        self.include_text = tk.Text(frame, width=64, height=5)
        self.include_text.pack(fill="x")
        self.include_text.insert("1.0", "\n".join(current.always_include))

        ttk.Label(
            frame, foreground="#777777", wraplength=470,
            text=("Leave the list empty unless something cannot carry tags: App Engine versions "
                  "have no labels, so their service/version name is the usual entry."),
        ).pack(anchor="w", pady=(8, 0))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Save", command=self._save).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=6)

        self.grab_set()

    def _save(self) -> None:
        key = self.key_var.get().strip()
        value = self.value_var.get().strip()
        if self.require_var.get() and not key:
            messagebox.showerror(
                "onoff", "Enter the tag key, or clear the \"Only show\" checkbox.", parent=self
            )
            return
        lines = self.include_text.get("1.0", "end").splitlines()
        self.result = FilterSettings(
            require_tag=self.require_var.get(),
            tag_key=key or "onoff",
            tag_value=value or "managed",
            always_include=[line.strip() for line in lines if line.strip()],
        )
        self.destroy()


class IngressDialog(tk.Toplevel):
    """Choose the ingress that Start applies to one Cloud Run service.

    The value is a declaration shared by every PC (onoff_data/ingress.json),
    not a snapshot of a stop, so any copy of onoff can start the service again.
    """

    def __init__(self, parent: tk.Misc, name: str, current: str, default: str) -> None:
        super().__init__(parent)
        self.title("Start ingress")
        self.transient(parent)
        self.result: str | None = None
        self._value = tk.StringVar(value=current or "")

        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=name).pack(anchor="w")
        ttk.Label(
            frame, foreground="#555555", wraplength=540,
            text="Ingress applied when this service is started from any PC.",
        ).pack(anchor="w", pady=(2, 10))

        ttk.Radiobutton(
            frame, text=f"Use the default ({ingress.label(default)})",
            variable=self._value, value="",
        ).pack(anchor="w", pady=2)
        for choice in ingress.CHOICES:
            ttk.Radiobutton(
                frame, text=ingress.DESCRIPTIONS[choice],
                variable=self._value, value=choice,
            ).pack(anchor="w", pady=2)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Save", command=self._save).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=6)
        self.grab_set()

    def _save(self) -> None:
        self.result = self._value.get()
        self.destroy()

