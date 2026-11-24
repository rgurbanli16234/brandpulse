"""Machine-readable API errors.

Endpoints raise ``HTTPException`` whose ``detail`` is a small JSON object
``{"code": ..., "message": ...}``. The frontend maps ``code`` to a translated,
user-friendly message while ``message`` stays an English developer hint.
"""

from __future__ import annotations

from fastapi import HTTPException


def error_detail(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def api_error(
    status_code: int,
    code: str,
    message: str,
    *,
    headers: dict[str, str] | None = None,
) -> HTTPException:
    return HTTPException(status_code=status_code, detail=error_detail(code, message), headers=headers)
