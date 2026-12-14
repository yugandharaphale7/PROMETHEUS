"""Explicit-approval broker for computer actions.

Every action is stored server-side before the user sees it. Approval references
only that stored record, so a token cannot be re-pointed at different work. The
parameters are fingerprinted, single use is enforced atomically in SQLite, and
every token expires.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..memory.database import Database, utc_now


class ApprovalError(Exception):
    """Base class for approval failures that are safe to show to the user."""


class ApprovalNotFound(ApprovalError):
    pass


class ApprovalExpired(ApprovalError):
    pass


class ApprovalConsumed(ApprovalError):
    pass


class ApprovalDenied(ApprovalError):
    pass


class ApprovalMismatch(ApprovalError):
    pass


class ActionRejected(ApprovalError):
    """The requested action failed validation before it could be proposed."""


def canonical_params(params: dict[str, Any]) -> str:
    return json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def params_fingerprint(params: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_params(params).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProposedAction:
    id: str
    tool: str
    params: dict[str, Any]
    summary: str
    scope: tuple[str, ...]
    consequences: str
    risk: str
    created_at: str
    expires_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "params": self.params,
            "summary": self.summary,
            "scope": list(self.scope),
            "consequences": self.consequences,
            "risk": self.risk,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "status": "pending",
        }


class PermissionBroker:
    def __init__(self, db: Database, ttl_seconds: int = 180) -> None:
        self._db = db
        self._ttl = int(ttl_seconds)

    def propose(
        self,
        tool: str,
        params: dict[str, Any],
        summary: str,
        scope: tuple[str, ...],
        consequences: str,
        risk: str,
    ) -> ProposedAction:
        now = datetime.now(timezone.utc)
        action = ProposedAction(
            id=secrets.token_urlsafe(24),
            tool=tool,
            params=params,
            summary=summary,
            scope=scope,
            consequences=consequences,
            risk=risk,
            created_at=now.isoformat(timespec="microseconds"),
            expires_at=(now + timedelta(seconds=self._ttl)).isoformat(timespec="microseconds"),
        )
        self._db.create_approval(
            {
                "id": action.id,
                "tool": action.tool,
                "params": canonical_params(action.params),
                "params_hash": params_fingerprint(action.params),
                "summary": action.summary,
                "scope": json.dumps(list(action.scope)),
                "consequences": action.consequences,
                "risk": action.risk,
                "created_at": action.created_at,
                "expires_at": action.expires_at,
            }
        )
        return action

    def claim(self, approval_id: str) -> dict[str, Any]:
        """Consume an approval and return the exact stored action.

        Raises ApprovalNotFound / ApprovalExpired / ApprovalConsumed /
        ApprovalDenied / ApprovalMismatch when the token is not usable.
        """
        row, reason = self._db.claim_approval(approval_id)
        if reason == "ok" and row is not None:
            stored_params = json.loads(row["params"])
            if params_fingerprint(stored_params) != row["params_hash"]:
                raise ApprovalMismatch("Approval record failed its integrity check.")
            return row
        if reason == "missing" or row is None:
            raise ApprovalNotFound("No such action.")
        if reason == "expired":
            raise ApprovalExpired("This approval has expired. Ask again to receive a new proposal.")
        if reason == "denied":
            raise ApprovalDenied("This action was denied.")
        if reason in ("used", "reused"):
            raise ApprovalConsumed("This approval has already been used.")
        raise ApprovalConsumed("This approval can no longer be used.")

    def deny(self, approval_id: str) -> dict[str, Any]:
        row, reason = self._db.decide_approval(approval_id, "denied")
        if reason == "missing" or row is None:
            raise ApprovalNotFound("No such action.")
        if reason == "expired":
            raise ApprovalExpired("This approval has already expired.")
        if reason != "ok":
            raise ApprovalConsumed("This action has already been decided.")
        return row

    def pending(self) -> list[dict[str, Any]]:
        return [self._public(row) for row in self._db.list_pending_approvals()]

    def get(self, approval_id: str) -> dict[str, Any] | None:
        row = self._db.get_approval(approval_id)
        return self._public(row) if row else None

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "tool": row["tool"],
            "params": json.loads(row["params"]),
            "summary": row["summary"],
            "scope": json.loads(row["scope"]),
            "consequences": row["consequences"],
            "risk": row["risk"],
            "status": row["status"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
        }
