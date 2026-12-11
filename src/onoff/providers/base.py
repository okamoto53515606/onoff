"""Provider interface.

The GUI talks to a CloudProvider; whether the commands are executed through
WSL CLIs (v1) or through SDKs with an encrypted vault (v2) is an implementation
detail behind this interface.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

from onoff.models import Resource

Progress = Callable[[str], None]


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    message: str = ""

    @classmethod
    def success(cls, message: str = "") -> "ActionResult":
        return cls(True, message)

    @classmethod
    def failure(cls, message: str) -> "ActionResult":
        return cls(False, message)


class CloudProvider(ABC):
    """One cloud account (AWS profile, GCP project, Azure subscription)."""

    name: str = ""

    def __init__(self, account: str) -> None:
        self.account = account
        # Filled by list_resources(); the UI shows these so a permission or
        # authentication problem is never silent.
        self.last_errors: list[str] = []

    @abstractmethod
    def list_resources(self, progress: Progress | None = None) -> list[Resource]:
        """Return every stop/start target in this account."""

    @abstractmethod
    def stop(self, resource: Resource) -> ActionResult:
        """Stop a resource, saving enough state to restore it later."""

    @abstractmethod
    def start(self, resource: Resource) -> ActionResult:
        """Start a resource, preferring the state saved by stop()."""

    def verify(self, resource: Resource) -> Resource | None:
        """Return the resource with its live state, or None if it cannot be read.

        Called for manual targets: the policy allows the per-resource Describe /
        Get calls onoff needs but not the List calls used for discovery, so the
        state can still be read one resource at a time.  Returning None keeps
        the "state not verified" placeholder.
        """
        return None

    def check_auth(self) -> tuple[bool, str]:
        """Return (authenticated, message). Override per provider."""
        return True, ""
