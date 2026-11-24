"""Admin-only endpoints (backup download). Disabled unless explicitly enabled.

The download endpoint is off by default and, when enabled, only serves backup
files to users whose email is listed in ``ADMIN_EMAILS``. Downloads are rate
limited and the response body is never logged.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse

from ..config import get_settings
from ..errors import api_error
from ..models import User
from ..services.backup import list_backups
from ..services.ratelimit import SlidingWindowRateLimiter
from .deps import get_current_user

router = APIRouter(prefix="/admin", tags=["admin"])

# A handful of downloads per admin per window is plenty for manual recovery.
_download_limiter = SlidingWindowRateLimiter(5, 300)


@router.get("/backups/{name}")
def download_backup(
    name: str,
    request: Request,
    user: User = Depends(get_current_user),
) -> FileResponse:
    """Download a backup file (admin only, disabled by default, rate limited)."""
    settings = get_settings()
    if not settings.enable_admin_backup_download:
        # Look like a missing route so the endpoint is invisible when disabled.
        raise api_error(status.HTTP_404_NOT_FOUND, "not_found", "Not found.")

    if not settings.is_admin_email(user.email):
        raise api_error(status.HTTP_403_FORBIDDEN, "forbidden", "Admin access required.")

    key = f"user:{user.id}"
    if _download_limiter.is_limited(key):
        raise api_error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_attempts",
            "Too many backup downloads. Please try again later.",
        )
    _download_limiter.record(key)

    # Only ever serve files that are actually in the backups directory (no traversal).
    match = next((b for b in list_backups() if b.name == name), None)
    if match is None:
        raise api_error(status.HTTP_404_NOT_FOUND, "backup_not_found", "Backup not found.")

    return FileResponse(match, media_type="application/octet-stream", filename=match.name)
