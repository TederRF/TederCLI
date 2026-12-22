"""Stable exit codes and the error type shared by the CLI and the MCP server."""

from __future__ import annotations

from enum import IntEnum
from typing import Any


class ExitCode(IntEnum):
    OK = 0
    INVALID_INPUT = 2
    DRC_VIOLATION = 3
    SOLVER_ERROR = 4
    NOT_FOUND = 5
    BUSY_OR_CANCELLED = 6
    SPEC_NOT_MET = 7


class AntennaError(Exception):
    """An error with a stable exit code and a machine-readable sub-code."""

    def __init__(
        self,
        message: str,
        *,
        code: ExitCode = ExitCode.INVALID_INPUT,
        subcode: str = "INVALID_INPUT",
        details: dict[str, Any] | None = None,
        hint: str | None = None,
        retryable: bool = False,
        next_action: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.subcode = subcode
        self.details = details or {}
        self.hint = hint
        self.retryable = retryable
        self.next_action = next_action

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "message": self.message,
            "exit_code": int(self.code),
            "subcode": self.subcode,
            "details": self.details,
        }
        if self.hint is not None:
            payload["hint"] = self.hint
        if self.retryable:
            payload["retryable"] = True
        if self.next_action is not None:
            payload["next_action"] = self.next_action
        return {
            "ok": False,
            "error": payload,
        }


def invalid(message: str, subcode: str = "INVALID_INPUT", **details: Any) -> AntennaError:
    return AntennaError(message, code=ExitCode.INVALID_INPUT, subcode=subcode, details=details)


def not_found(message: str, subcode: str = "NOT_FOUND", **details: Any) -> AntennaError:
    return AntennaError(message, code=ExitCode.NOT_FOUND, subcode=subcode, details=details)
