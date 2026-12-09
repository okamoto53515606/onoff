"""Unit tests for the encrypted vault.

Run: uv run python -m unittest discover -s tests -v
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from onoff.vault import Vault, VaultError


class VaultTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "vault.dat"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_roundtrip(self) -> None:
        vault = Vault(self.path)
        vault.create("correct horse battery")
        vault.put("aws:okamo", {"access_key_id": "AKIA", "secret": "s"})
        vault.lock()

        reopened = Vault(self.path)
        reopened.unlock("correct horse battery")
        self.assertEqual(reopened.get("aws:okamo"), {"access_key_id": "AKIA", "secret": "s"})

    def test_wrong_password(self) -> None:
        vault = Vault(self.path)
        vault.create("right password")
        vault.lock()

        with self.assertRaises(VaultError):
            Vault(self.path).unlock("wrong password")

    def test_plaintext_is_not_written(self) -> None:
        vault = Vault(self.path)
        vault.create("password123")
        vault.put("gcp:proj", {"private_key": "SECRET-VALUE"})
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn("SECRET-VALUE", raw)
        self.assertNotIn("password123", raw)

    def test_existing_vault_cannot_be_recreated(self) -> None:
        Vault(self.path).create("password123")
        with self.assertRaises(VaultError):
            Vault(self.path).create("password456")


if __name__ == "__main__":
    unittest.main()
