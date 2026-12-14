"""Capture the Start ingress column and its dialog for the README.

Runs the real main window against the test GCP project with the master
password supplied programmatically, waits for the listing, then parks a few
declarations so both a declared value and "(default)" are visible.

    .venv\\Scripts\\python.exe scripts/testenv/screenshot_start_ingress.py
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import onoff.app as app_mod
from onoff.ingress import INGRESS_ALL
from onoff.storage import IngressStore, get_data_dir
from onoff.vault import Vault

PASSWORD = "screenshot-password"
OUT_DIR = Path("docs/screenshot")
MAIN_OUT = OUT_DIR / "start_ingress.png"
DIALOG_OUT = OUT_DIR / "start_ingress_dialog.png"
PROJECT = "okamo1-153103"


def _run_with_pump(args: list[str], pump) -> None:
    """Run PowerShell capture while keeping Tk responsive.

    PrintWindow asks the window to paint; if this thread is blocked in
    subprocess.run the Tk window never answers and the capture deadlocks.
    """
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)
    while proc.poll() is None:
        pump()
        time.sleep(0.05)
    output = proc.stdout.read().strip() if proc.stdout else ""
    if proc.returncode != 0:
        raise SystemExit(f"capture failed: {output}")
    print(output)


def snap_window(path: Path, pump) -> None:
    _run_with_pump(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         "scripts/capture_window.ps1", "-ProcessId", str(os.getpid()), "-Out", str(path)],
        pump,
    )


def snap_foreground(path: Path, pump) -> None:
    _run_with_pump(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         "scripts/capture_foreground.ps1", "-Out", str(path)],
        pump,
    )


def ensure_vault() -> None:
    vault = Vault(get_data_dir() / "vault.dat")
    if vault.exists:
        vault.unlock(PASSWORD)
    else:
        vault.create(PASSWORD)
    sa = json.loads((get_data_dir() / "sa.json").read_text(encoding="utf-8"))
    from onoff.credentials import CredentialStore

    CredentialStore(vault).set("gcp", PROJECT, sa)


def main() -> None:
    ensure_vault()
    app_mod.ask_password = lambda *a, **k: PASSWORD  # skip the modal prompt
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    app = app_mod.OnOffApp()
    app.root.geometry("1240x620+80+60")
    app.root.update()
    target = next(
        (p for p in app.providers if p.name == "gcp"),
        None,
    )
    if target is None:
        raise SystemExit("no gcp provider registered")
    label = app._provider_label(target)
    app.account_box.set(label)
    app._on_account_selected()

    # Wait for the listing to finish.
    deadline = time.time() + 120
    while time.time() < deadline and (app.busy or not app.resources):
        app.root.update()
        time.sleep(0.2)
    print(f"resources: {len(app.resources)}")

    # Declarations that make the column readable: one declared, one default.
    store = IngressStore()
    for res in app.resources:
        if res.name == "onoff-test-run":
            store.set(res.key, INGRESS_ALL)
        else:
            store.set(res.key, "")
    app._render()
    app.root.update()
    app.root.lift()
    app.root.focus_force()
    app.root.update()
    snap_window(MAIN_OUT, app.root.update)

    res = next((r for r in app.resources if r.name == "onoff-test-run"), None)
    if res is not None:
        dialog = app_mod.IngressDialog(
            app.root, res.name, store.get(res.key), app.settings.gcp.default_cloudrun_ingress
        )
        dialog.lift()
        dialog.focus_force()
        dialog.update()
        time.sleep(0.5)
        dialog.update()
        snap_foreground(DIALOG_OUT, dialog.update)
        dialog.destroy()

    app.root.destroy()


if __name__ == "__main__":
    main()
