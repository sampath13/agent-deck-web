"""Errors that carry an HTTP status, shared by the core and the provider adapters."""

from __future__ import annotations


class ControlError(Exception):
    """An error with an HTTP status the API layer reports as ``{detail}``."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
