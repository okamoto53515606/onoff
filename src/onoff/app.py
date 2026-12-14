"""onoff main window."""

from __future__ import annotations

import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Callable
from tkinter import messagebox, simpledialog, ttk
import tkinter as tk

from onoff import __version__, ingress as ingress_rules
from onoff.credentials import CredentialStore
from onoff.dialogs import (
    CredentialsDialog,
    FilterDialog,
    IngressDialog,
    TargetsDialog,
    ask_password,
)
from onoff.models import Kind, Resource
from onoff.providers.base import ActionResult, CloudProvider
from onoff.providers.factory import build_providers
from onoff.settings import SettingsStore
from onoff.storage import (
    CommentStore,
    IngressStore,
    StateStore,
    get_log_dir,
    get_resource_dir,
)
from onoff.targets import for_account as targets_for_account
from onoff.vault import Vault, VaultError

CHECKED = "\u2611"
UNCHECKED = "\u2610"
PLACEHOLDER = "Select an account"


class OnOffApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(f"onoff {__version__}")
        self.root.geometry("980x560")
        self.root.minsize(820, 420)
        self._apply_icon()

        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        self.state = StateStore()
        self.comments = CommentStore()
        self.ingress = IngressStore()
        self.vault: Vault | None = self._unlock_vault()
        self.providers = build_providers(self.settings, self.state, self.vault)

        self.resources: list[Resource] = []
        self.visible: list[Resource] = []
        self.checked: set[str] = set()
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.busy = False
        self._loading_label: str | None = None
        self._loading_started = 0.0
        self._loading_provider: CloudProvider | None = None

        self._build_ui()
        self.root.after(100, self._poll)
        if self.providers:
            self._set_status("Select an account to load its resources.")
        else:
            self._set_status("No credentials yet. Press Credentials... to add them.")

    # -- UI ---------------------------------------------------------------
    def _apply_icon(self) -> None:
        icon = get_resource_dir() / "onoff.ico"
        if icon.exists():
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

    def _build_ui(self) -> None:
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Change master password...",
                              command=self._change_master_password)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.destroy)
        menubar.add_cascade(label="File", menu=file_menu)
        self.file_menu = file_menu

        tools_menu = tk.Menu(menubar, tearoff=False)
        tools_menu.add_command(label="Credentials...", command=self._edit_credentials)
        tools_menu.add_command(label="Manual targets...", command=self._edit_targets)
        tools_menu.add_separator()
        tools_menu.add_command(label="Tag filter...", command=self._edit_filter)
        menubar.add_cascade(label="Tools", menu=tools_menu)
        self.tools_menu = tools_menu

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="About onoff", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)
        self.root.config(menu=menubar)

        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 8))

        ttk.Label(header, text="Account").pack(side="left")
        self.account_var = tk.StringVar()
        self.account_box = ttk.Combobox(
            header,
            textvariable=self.account_var,
            state="readonly",
            width=48,
            values=[PLACEHOLDER, *[self._provider_label(p) for p in self.providers]],
        )
        self.account_box.pack(side="left", padx=(6, 12))
        self.account_box.bind("<<ComboboxSelected>>", lambda _e: self._on_account_selected())
        self.account_box.current(0)

        self.reload_btn = ttk.Button(header, text="Reload", command=self.reload_current)
        self.reload_btn.pack(side="left")
        self.cred_btn = ttk.Button(header, text="Credentials...", command=self._edit_credentials)
        self.cred_btn.pack(side="left", padx=(6, 0))

        self.tag_var = tk.BooleanVar(value=self.settings.filter.require_tag)
        self.tag_chk = ttk.Checkbutton(
            header,
            text=f"Only tagged ({self.settings.filter.tag_key}={self.settings.filter.tag_value})",
            variable=self.tag_var,
            command=self._render,
        )
        self.tag_chk.pack(side="right")

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x", pady=(0, 8))
        self.select_all_btn = ttk.Button(toolbar, text="Select all", command=self.select_all)
        self.select_all_btn.pack(side="left")
        self.clear_btn = ttk.Button(toolbar, text="Clear", command=self.clear_selection)
        self.clear_btn.pack(side="left", padx=(6, 18))
        self.stop_btn = ttk.Button(toolbar, text="Stop selected", command=lambda: self._apply(True))
        self.stop_btn.pack(side="left")
        self.start_btn = ttk.Button(toolbar, text="Start selected", command=lambda: self._apply(False))
        self.start_btn.pack(side="left", padx=(6, 0))

        body = ttk.Frame(outer)
        body.pack(fill="both", expand=True)

        columns = ("check", "name", "kind", "region", "status", "ingress", "comment")
        self.tree = ttk.Treeview(body, columns=columns, show="headings", selectmode="browse")
        headings = {
            "check": "",
            "name": "Name",
            "kind": "Type",
            "region": "Region",
            "status": "Status",
            "ingress": "Start ingress",
            "comment": "Comment",
        }
        widths = {"check": 34, "name": 260, "kind": 150, "region": 110, "status": 170,
                  "ingress": 150, "comment": 240}
        for col in columns:
            self.tree.heading(col, text=headings[col])
            anchor = "center" if col == "check" else "w"
            self.tree.column(col, width=widths[col], anchor=anchor, stretch=(col in ("name", "comment")))

        scroll = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.tree.tag_configure("stopped", foreground="#777777")
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<space>", self._on_space)

        status = ttk.Frame(outer)
        status.pack(fill="x", pady=(8, 0))
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(status, textvariable=self.status_var, anchor="w").pack(
            side="left", fill="x", expand=True
        )
        self.progress = ttk.Progressbar(status, mode="indeterminate", length=140)

    # -- helpers ----------------------------------------------------------
    def _provider(self) -> CloudProvider | None:
        index = self.account_box.current()
        if 1 <= index <= len(self.providers):
            return self.providers[index - 1]
        return None

    def _on_account_selected(self) -> None:
        if self.account_box.current() <= 0:
            self.resources = []
            self.visible = []
            self.checked.clear()
            self.tree.delete(*self.tree.get_children())
            self._set_status("Select an account to load its resources.")
            return
        self.reload_current()

    @staticmethod
    def _provider_label(provider: CloudProvider) -> str:
        account = provider.account
        if provider.name == "azure" and len(account) > 12:
            account = account[:8] + "..."
        return f"{provider.name} / {account}"

    # -- portable credentials --------------------------------------------
    def _unlock_vault(self) -> Vault | None:
        vault = Vault()
        if not vault.exists:
            password = ask_password(self.root, "Create the onoff master password", confirm=True)
            if not password:
                return None
            vault.create(password)
            return vault
        password = ask_password(self.root, "onoff master password")
        if not password:
            return None
        try:
            vault.unlock(password)
        except VaultError as exc:
            messagebox.showerror("onoff", str(exc), parent=self.root)
            return None
        return vault

    def _edit_credentials(self) -> None:
        if self.vault is None:
            self.vault = self._unlock_vault()
            if self.vault is None:
                return
        dialog = CredentialsDialog(
            self.root,
            CredentialStore(self.vault),
            "",
            "",
            "",
        )
        self.root.wait_window(dialog)
        if dialog.changed:
            self._rebuild_providers()

    def _show_about(self) -> None:
        messagebox.showinfo(
            "About onoff",
            f"onoff {__version__}\n\nBulk stop/start for AWS, GCP and Azure test resources.\n"
            "Credentials are stored in an encrypted vault next to the exe.",
            parent=self.root,
        )

    def _change_master_password(self) -> None:
        if self.vault is None:
            self.vault = self._unlock_vault()
            if self.vault is None:
                return
        current = ask_password(self.root, "Current master password")
        if not current:
            return
        new = ask_password(self.root, "New master password", confirm=True)
        if not new:
            return
        try:
            self.vault.change_password(current, new)
        except VaultError as exc:
            messagebox.showerror("onoff", str(exc), parent=self.root)
            return
        messagebox.showinfo("onoff", "The master password was changed.", parent=self.root)

    def _edit_targets(self) -> None:
        accounts: dict[str, list[str]] = {name: [] for name in ("aws", "gcp", "azure")}
        for provider in self.providers:
            accounts.setdefault(provider.name, []).append(provider.account)
        dialog = TargetsDialog(self.root, accounts)
        self.root.wait_window(dialog)
        if not dialog.changed:
            return
        current = self._provider()
        if current is None:
            self._set_status("Manual targets saved. Select an account to load its resources.")
        else:
            self._set_status(
                f"Manual targets saved — press Reload to apply them to "
                f"{self._provider_label(current)}."
            )

    def _edit_filter(self) -> None:
        dialog = FilterDialog(self.root, self.settings.filter)
        self.root.wait_window(dialog)
        if dialog.result is None:
            return
        self.settings.filter = dialog.result
        self.settings_store.save(self.settings)
        self.tag_var.set(self.settings.filter.require_tag)
        self.tag_chk.configure(
            text=f"Only tagged ({self.settings.filter.tag_key}="
                 f"{self.settings.filter.tag_value})"
        )
        self._render()

    def _rebuild_providers(self) -> None:
        self.providers = build_providers(self.settings, self.state, self.vault)
        self.account_box["values"] = [
            PLACEHOLDER, *[self._provider_label(p) for p in self.providers]
        ]
        self.account_box.current(0)
        self.resources = []
        self.visible = []
        self.checked.clear()
        self.tree.delete(*self.tree.get_children())
        if self.providers:
            self._set_status("Credentials saved. Select an account to load its resources.")
        else:
            self._set_status("No credentials yet. Press Credentials... to add them.")

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for widget in (self.reload_btn, self.select_all_btn, self.clear_btn,
                       self.stop_btn, self.start_btn, self.cred_btn):
            widget.configure(state="disabled" if busy else "normal")
        self.account_box.configure(state="disabled" if busy else "readonly")
        if busy:
            self._loading_started = time.monotonic()
            self.progress.pack(side="right")
            self.progress.start(12)
            self._tick()
        else:
            self.progress.stop()
            self.progress.pack_forget()
            self._loading_label = None

    def _tick(self) -> None:
        if not self.busy:
            return
        elapsed = int(time.monotonic() - self._loading_started)
        label = self._loading_label or "Working"
        self._set_status(f"{label} ... {elapsed}s")
        self.root.after(500, self._tick)

    def _background(self, work: Callable[[], Any], on_success: Callable[[Any], None]) -> None:
        def runner() -> None:
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001 - surface any provider error
                traceback.print_exc()
                self.events.put(("error", exc))
            else:
                self.events.put(("success", (on_success, result)))

        threading.Thread(target=runner, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "status":
                    self._set_status(str(payload))
                elif kind == "progress":
                    self._loading_label = str(payload)
                elif kind == "error":
                    self._set_busy(False)
                    self._set_status(f"Error: {payload}")
                    messagebox.showerror("onoff", str(payload), parent=self.root)
                elif kind == "success":
                    callback, result = payload
                    callback(result)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _log(self, message: str) -> None:
        try:
            path = get_log_dir() / f"onoff-{datetime.now():%Y%m%d}.log"
            with path.open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
        except OSError:
            pass

    # -- data -------------------------------------------------------------
    def reload_current(self) -> None:
        provider = self._provider()
        if provider is None:
            return
        self._loading_provider = provider
        self._loading_label = f"Loading {self._provider_label(provider)}"
        self._set_busy(True)

        def work() -> list[Resource]:
            resources = provider.list_resources(
                lambda msg: self.events.put(("progress", msg)))
            # A manual target exists because listing is not allowed, but the
            # per-resource Describe / Get calls usually are, so read the real
            # state instead of showing "state not verified" forever.
            existing = {res.key for res in resources}
            for extra in targets_for_account(provider.name, provider.account):
                if extra.key in existing:
                    continue
                try:
                    resources.append(provider.verify(extra) or extra)
                except Exception as exc:  # noqa: BLE001 - verification is best effort
                    provider.last_errors.append(f"verify {extra.name}: {exc}")
                    resources.append(extra)
            return resources

        self._background(work, self._on_loaded)

    def _on_loaded(self, resources: list[Resource]) -> None:
        provider = self._loading_provider
        for res in resources:
            res.comment = self.comments.get(res.key)
        self.resources = resources
        self.checked &= {r.key for r in resources}
        self._set_busy(False)
        self._render()
        if provider is not None and provider.last_errors:
            errors = provider.last_errors
            for error in errors:
                self._log(f"list warning {provider.name}/{provider.account}: {error}")
            self._set_status(
                f"Loaded with {len(errors)} warning(s) — details in logs/onoff-YYYYMMDD.log"
            )

    def _render(self) -> None:
        only_tagged = self.tag_var.get()
        tag_key = self.settings.filter.tag_key
        tag_value = self.settings.filter.tag_value
        always_include = self.settings.filter.always_include

        def included(res: Resource) -> bool:
            if not only_tagged:
                return True
            # Manual targets are named by hand, so the tag filter never hides them.
            if res.meta.get("manual"):
                return True
            if any(part and part in res.id for part in always_include):
                return True
            return res.matches_tag_filter(tag_key, tag_value)

        self.visible = [r for r in self.resources if included(r)]
        declared = self.ingress.all()
        self.tree.delete(*self.tree.get_children())
        for res in self.visible:
            self.tree.insert(
                "",
                "end",
                iid=res.key,
                values=(
                    CHECKED if res.key in self.checked else UNCHECKED,
                    res.name,
                    res.kind_label,
                    res.region,
                    f"{res.glyph} {res.status}".strip(),
                    self._ingress_text(res, declared),
                    res.comment,
                ),
                tags=("stopped",) if res.state == "stopped" else (),
            )
        self._update_status()

    def _ingress_text(self, res: Resource, declared: dict[str, str]) -> str:
        """What Start will apply, so the column is honest even before editing."""
        if res.kind != Kind.CLOUD_RUN:
            return ""
        value = declared.get(res.key, "")
        if value:
            return ingress_rules.label(value)
        default = self.settings.gcp.default_cloudrun_ingress
        return f"{ingress_rules.label(default)} (default)"

    def _update_status(self) -> None:
        provider = self._provider()
        scope = self._provider_label(provider) if provider else "-"
        self._set_status(
            f"{scope}: {len(self.resources)} resources, {len(self.visible)} shown, "
            f"{len(self.checked)} selected"
        )

    # -- selection --------------------------------------------------------
    def _toggle(self, key: str) -> None:
        if key in self.checked:
            self.checked.remove(key)
        else:
            self.checked.add(key)
        if self.tree.exists(key):
            values = list(self.tree.item(key, "values"))
            values[0] = CHECKED if key in self.checked else UNCHECKED
            self.tree.item(key, values=values)
        self._update_status()

    def _on_click(self, event: tk.Event) -> str | None:
        if self.tree.identify_region(event.x, event.y) != "cell":
            return None
        if self.tree.identify_column(event.x) != "#1":
            return None
        key = self.tree.identify_row(event.y)
        if key:
            self._toggle(key)
        return "break"

    def _on_space(self, _event: tk.Event) -> str | None:
        selection = self.tree.selection()
        if selection:
            self._toggle(selection[0])
        return "break"

    def _on_double_click(self, event: tk.Event) -> None:
        key = self.tree.identify_row(event.y)
        if not key:
            return
        resource = next((r for r in self.resources if r.key == key), None)
        if resource is None:
            return
        # Column order: check, name, kind, region, status, ingress, comment
        if self.tree.identify_column(event.x) == "#6":
            if resource.kind == Kind.CLOUD_RUN:
                self._edit_ingress(resource)
            return
        current = self.comments.get(key)
        new_value = simpledialog.askstring(
            "Comment",
            f"Note for {resource.name}:",
            initialvalue=current,
            parent=self.root,
        )
        if new_value is None:
            return
        self.comments.set(key, new_value)
        resource.comment = new_value
        if self.tree.exists(key):
            values = list(self.tree.item(key, "values"))
            values[6] = new_value
            self.tree.item(key, values=values)

    def _edit_ingress(self, resource: Resource) -> None:
        dialog = IngressDialog(
            self.root,
            resource.name,
            self.ingress.get(resource.key),
            self.settings.gcp.default_cloudrun_ingress,
        )
        self.root.wait_window(dialog)
        if dialog.result is None:
            return
        self.ingress.set(resource.key, dialog.result)
        self._render()

    def select_all(self) -> None:
        self.checked.update(r.key for r in self.visible)
        for res in self.visible:
            if self.tree.exists(res.key):
                values = list(self.tree.item(res.key, "values"))
                values[0] = CHECKED
                self.tree.item(res.key, values=values)
        self._update_status()

    def clear_selection(self) -> None:
        self.checked.clear()
        for res in self.visible:
            if self.tree.exists(res.key):
                values = list(self.tree.item(res.key, "values"))
                values[0] = UNCHECKED
                self.tree.item(res.key, values=values)
        self._update_status()

    # -- actions ----------------------------------------------------------
    def _selected(self) -> list[Resource]:
        return [r for r in self.visible if r.key in self.checked]

    def _apply(self, stopping: bool) -> None:
        provider = self._provider()
        if provider is None or self.busy:
            return
        selected = self._selected()
        if not selected:
            messagebox.showinfo("onoff", "Select at least one resource.", parent=self.root)
            return

        verb = "Stop" if stopping else "Start"
        counts: dict[str, int] = {}
        for res in selected:
            counts[res.kind_label] = counts.get(res.kind_label, 0) + 1
        summary = "\n".join(f"  {label}: {n}" for label, n in sorted(counts.items()))
        if not messagebox.askyesno(
            verb,
            f"{verb} {len(selected)} resource(s) in {provider.name}/{provider.account}?\n\n{summary}",
            parent=self.root,
        ):
            return

        action = provider.stop if stopping else provider.start
        self._loading_label = f"{verb}ping {len(selected)} resource(s)"
        self._set_busy(True)

        def work() -> list[tuple[Resource, ActionResult]]:
            results: list[tuple[Resource, ActionResult]] = []
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = {pool.submit(action, res): res for res in selected}
                for future in as_completed(futures):
                    res = futures[future]
                    try:
                        outcome = future.result()
                    except Exception as exc:  # noqa: BLE001
                        outcome = ActionResult.failure(str(exc))
                    results.append((res, outcome))
            return results

        self._background(work, lambda results: self._on_applied(verb, results))

    def _on_applied(self, verb: str, results: list[tuple[Resource, ActionResult]]) -> None:
        failures = [(res, out) for res, out in results if not out.ok]
        for res, out in results:
            self._log(f"{verb} {res.provider}/{res.account}/{res.id}: {out.ok} {out.message}")
        if failures:
            detail = "\n".join(f"{res.name}: {out.message}" for res, out in failures[:10])
            messagebox.showwarning(
                "onoff",
                f"{len(results) - len(failures)} succeeded, {len(failures)} failed.\n\n{detail}",
                parent=self.root,
            )
        self._set_busy(False)
        self.reload_current()

    # -- lifecycle --------------------------------------------------------
    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    OnOffApp().run()


if __name__ == "__main__":
    main()
