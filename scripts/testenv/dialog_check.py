"""Check the credentials dialog: Azure JSON paste and AWS secret prefill."""

from __future__ import annotations

import json
import tempfile
import tkinter as tk
from pathlib import Path

from onoff.credentials import CredentialStore
from onoff.dialogs import CredentialsDialog
from onoff.vault import Vault


def main() -> None:
    root = tk.Tk()
    vault = Vault(Path(tempfile.mkdtemp()) / "vault.dat")
    vault.create("password123")
    store = CredentialStore(vault)

    dialog = CredentialsDialog(root, store, "", "", "")
    dialog.provider_var.set("azure")
    dialog._switch_provider()
    dialog.account_var.set("azure")
    sp = json.loads(Path("onoff_data/sp.json").read_text(encoding="utf-8"))
    dialog.az_json.insert(
        "1.0",
        json.dumps({"tenant": sp["tenant"], "appId": sp["appId"], "password": sp["password"]}),
    )
    dialog._save()
    print("azure accounts:", [k for k in store.accounts() if k.startswith("azure:")])

    store.set("aws", "p1", {"access_key_id": "AKIA", "secret_access_key": "SECRET"})
    dialog2 = CredentialsDialog(root, store, "", "", "")
    dialog2.account_var.set("p1")
    dialog2._load_existing()
    print("aws secret prefilled:", dialog2.aws_secret.get())
    root.destroy()


if __name__ == "__main__":
    main()
