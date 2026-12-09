"""Encrypted credential vault used by the portable (SDK) backend.

The vault lives next to the exe (onoff_data/vault.dat) so the whole folder can
be copied.  The master password is never stored: the file only contains a salt,
a nonce and the AES-GCM ciphertext.

Format (JSON):
    {"version": 1, "kdf": "argon2id", "salt": b64, "nonce": b64, "data": b64}
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from onoff.storage import get_data_dir

_AAD = b"onoff-vault-v1"
_VERIFY = "onoff"
_VERSION = 1

# Argon2id parameters (OWASP 2024 recommendation for interactive logins).
_TIME_COST = 3
_MEMORY_COST = 65536  # KiB = 64 MiB
_LANES = 4
_KEY_LEN = 32


class VaultError(RuntimeError):
    """Vault is missing, locked, or the password is wrong."""


def _b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def _derive_key(password: str, salt: bytes) -> bytes:
    kdf = Argon2id(
        salt=salt,
        length=_KEY_LEN,
        iterations=_TIME_COST,
        lanes=_LANES,
        memory_cost=_MEMORY_COST,
    )
    return kdf.derive(password.encode("utf-8"))


class Vault:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (get_data_dir() / "vault.dat")
        self._key: bytes | None = None
        self._items: dict[str, Any] = {}

    # -- state ------------------------------------------------------------
    @property
    def exists(self) -> bool:
        return self.path.exists()

    @property
    def unlocked(self) -> bool:
        return self._key is not None

    def _require_unlocked(self) -> bytes:
        if self._key is None:
            raise VaultError("Vault is locked.")
        return self._key

    # -- lifecycle --------------------------------------------------------
    def create(self, password: str) -> None:
        """Create a new empty vault. Fails if one already exists."""
        if self.exists:
            raise VaultError("A vault already exists.")
        if len(password) < 8:
            raise VaultError("The master password must be at least 8 characters.")
        salt = os.urandom(16)
        self._key = _derive_key(password, salt)
        self._items = {}
        self._write(salt)

    def unlock(self, password: str) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            salt = _b64d(raw["salt"])
            nonce = _b64d(raw["nonce"])
            ciphertext = _b64d(raw["data"])
        except FileNotFoundError as exc:
            raise VaultError("No vault found.") from exc
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            raise VaultError("The vault file is corrupted.") from exc

        key = _derive_key(password, salt)
        try:
            payload = json.loads(AESGCM(key).decrypt(nonce, ciphertext, _AAD))
        except InvalidTag as exc:
            raise VaultError("Wrong master password.") from exc
        if payload.get("check") != _VERIFY:
            raise VaultError("The vault file is corrupted.")
        self._key = key
        self._items = payload.get("items") or {}

    def lock(self) -> None:
        self._key = None
        self._items = {}

    def change_password(self, old_password: str, new_password: str) -> None:
        self.unlock(old_password)
        if len(new_password) < 8:
            raise VaultError("The master password must be at least 8 characters.")
        salt = os.urandom(16)
        self._key = _derive_key(new_password, salt)
        self._write(salt)

    # -- data -------------------------------------------------------------
    def get(self, key: str) -> dict[str, Any] | None:
        self._require_unlocked()
        value = self._items.get(key)
        return dict(value) if isinstance(value, dict) else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        self._require_unlocked()
        self._items[key] = dict(value)
        self._write(self._current_salt())

    def remove(self, key: str) -> None:
        self._require_unlocked()
        if key in self._items:
            del self._items[key]
            self._write(self._current_salt())

    def keys(self) -> list[str]:
        self._require_unlocked()
        return sorted(self._items)

    # -- file io ----------------------------------------------------------
    def _current_salt(self) -> bytes:
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        return _b64d(raw["salt"])

    def _write(self, salt: bytes) -> None:
        key = self._require_unlocked()
        nonce = os.urandom(12)
        payload = {"check": _VERIFY, "items": self._items}
        ciphertext = AESGCM(key).encrypt(
            nonce, json.dumps(payload, ensure_ascii=False).encode("utf-8"), _AAD
        )
        document = {
            "version": _VERSION,
            "kdf": "argon2id",
            "salt": _b64e(salt),
            "nonce": _b64e(nonce),
            "data": _b64e(ciphertext),
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(document, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
