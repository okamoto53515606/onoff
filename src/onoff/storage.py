"""Portable storage.

Everything is kept next to onoff.exe (or the project root during development)
so the whole folder can be copied to another machine.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

DATA_DIR_NAME = "onoff_data"
_LOCK = threading.Lock()


def get_app_dir() -> Path:
    """Return the directory that holds the exe (or the project root)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    # src/onoff/storage.py -> src/onoff -> src -> project root
    return Path(__file__).resolve().parent.parent.parent


def get_data_dir() -> Path:
    d = get_app_dir() / DATA_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_log_dir() -> Path:
    d = get_app_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return base / "resources"
    return get_app_dir() / "resources"


class JsonStore:
    """A small JSON document with atomic writes."""

    def __init__(self, filename: str, default: Any) -> None:
        self.path = get_data_dir() / filename
        self._default = default

    def load(self) -> Any:
        try:
            with self.path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return copy.deepcopy(self._default)
        except (json.JSONDecodeError, OSError):
            # Keep the broken file for inspection instead of discarding it.
            try:
                self.path.replace(self.path.with_suffix(self.path.suffix + ".bak"))
            except OSError:
                pass
            return copy.deepcopy(self._default)

    def save(self, data: Any) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)


class CommentStore:
    """Free-form notes per resource, keyed by provider:account:id."""

    def __init__(self) -> None:
        self._store = JsonStore("comments.json", {})

    def all(self) -> dict[str, str]:
        data = self._store.load()
        return data if isinstance(data, dict) else {}

    def get(self, key: str) -> str:
        return self.all().get(key, "")

    def set(self, key: str, comment: str) -> None:
        with _LOCK:
            data = self.all()
            if comment.strip():
                data[key] = comment
            else:
                data.pop(key, None)
            self._store.save(data)


class IngressStore:
    """The ingress to apply on Start, keyed by provider:account:id.

    A declaration, not a snapshot: it is the same on every PC that shares the
    folder, so any copy of onoff can start a service another one stopped.
    """

    def __init__(self) -> None:
        self._store = JsonStore("ingress.json", {})

    def all(self) -> dict[str, str]:
        data = self._store.load()
        return data if isinstance(data, dict) else {}

    def get(self, key: str) -> str:
        return self.all().get(key, "")

    def set(self, key: str, value: str) -> None:
        with _LOCK:
            data = self.all()
            if value.strip():
                data[key] = value
            else:
                data.pop(key, None)
            self._store.save(data)


class StateStore:
    """Pre-stop snapshots used to restore the previous configuration."""

    def __init__(self) -> None:
        self._store = JsonStore("state.json", {})

    def all(self) -> dict[str, dict[str, Any]]:
        data = self._store.load()
        return data if isinstance(data, dict) else {}

    def get(self, key: str) -> dict[str, Any] | None:
        return self.all().get(key)

    def put(self, key: str, kind: str, saved_at: str, data: dict[str, Any]) -> None:
        with _LOCK:
            all_data = self.all()
            all_data[key] = {"saved_at": saved_at, "kind": kind, "data": data}
            self._store.save(all_data)

    def remove(self, key: str) -> None:
        with _LOCK:
            all_data = self.all()
            if key in all_data:
                del all_data[key]
                self._store.save(all_data)
