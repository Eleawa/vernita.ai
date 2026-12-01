"""Consistent HTTP errors for the API."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


class APIError(HTTPException):
    """An HTTP error with a machine-readable code and optional hints."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        hints: list[str] | None = None,
        **extra: Any,
    ) -> None:
        self.code = code
        detail: dict[str, Any] = {"code": code, "message": message}
        if hints:
            detail["hints"] = hints
        detail.update(extra)
        super().__init__(status_code=status_code, detail=detail)
