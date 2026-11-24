"""Authentication endpoints: register, login, password reset, account management."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..errors import api_error
from ..models import Business, PasswordResetToken, User, utcnow
from ..schemas.auth import (
    ChangePasswordIn,
    LoginIn,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    RegisterIn,
    TokenOut,
    UserOut,
)
from ..security import (
    constant_time_equals,
    create_access_token,
    generate_reset_token,
    hash_password,
    hash_token,
    verify_password,
)
from ..services.email import send_email
from ..services.ratelimit import SlidingWindowRateLimiter, client_ip
from .deps import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

_settings = get_settings()
# Login/register share the "10 failed attempts / 5 minutes" budget per IP and per email.
_login_limiter = SlidingWindowRateLimiter(
    _settings.auth_rate_limit_attempts, _settings.auth_rate_limit_window_seconds
)
_register_limiter = SlidingWindowRateLimiter(
    _settings.auth_rate_limit_attempts, _settings.auth_rate_limit_window_seconds
)
_reset_limiter = SlidingWindowRateLimiter(
    _settings.auth_rate_limit_attempts, _settings.auth_rate_limit_window_seconds
)

# Serialises the "count users then insert" step so two concurrent registrations
# cannot both pass the cap check (single-instance, single-worker deployment).
_REGISTER_LOCK = threading.Lock()

_GENERIC_LOGIN_ERROR = "Invalid credentials"
_TOO_MANY = "Too many attempts. Please try again in a few minutes."


def reset_auth_rate_limits() -> None:
    """Clear the in-memory auth limiters (used by tests to stay deterministic)."""
    _login_limiter.clear()
    _register_limiter.clear()
    _reset_limiter.clear()


def _token_response(user: User, business: Business) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(user.id, business.id),
        user=user,
        business=business,
    )


def _too_many(headers: dict[str, str] | None = None) -> HTTPException:
    return api_error(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts", _TOO_MANY, headers=headers)


def _rate_limit_keys(request: Request, email: str) -> list[str]:
    return [f"ip:{client_ip(request)}", f"email:{email.strip().lower()}"]


def _is_limited(limiter: SlidingWindowRateLimiter, keys: list[str]) -> bool:
    return any(limiter.is_limited(key) for key in keys)


def _record_failures(limiter: SlidingWindowRateLimiter, keys: list[str]) -> None:
    for key in keys:
        limiter.record(key)


def _count_capped_users(db: Session) -> int:
    """Count users that count toward MAX_USERS (a configured seed account does not)."""
    stmt = select(func.count()).select_from(User)
    seed_email = (_settings.seed_account_email or "").strip().lower()
    if seed_email:
        stmt = stmt.where(func.lower(User.email) != seed_email)
    return int(db.scalar(stmt) or 0)


def _enforce_password_length(password: str) -> None:
    if len(password) < _settings.min_password_length:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "password_too_short",
            f"Password must be at least {_settings.min_password_length} characters.",
        )


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    """Create a business plus its first (owner) user and return a token."""
    email = payload.email.strip().lower()
    keys = _rate_limit_keys(request, email)
    if _is_limited(_register_limiter, keys):
        raise _too_many()

    settings = get_settings()

    # Invite code: required and compared in constant time when configured.
    invite = settings.effective_invite_code
    if invite is not None and not constant_time_equals(payload.invite_code, invite):
        _record_failures(_register_limiter, keys)
        raise api_error(
            status.HTTP_403_FORBIDDEN,
            "invalid_invite_code",
            "A valid invite code is required to register.",
        )

    try:
        _enforce_password_length(payload.password)
    except HTTPException:
        _record_failures(_register_limiter, keys)
        raise

    with _REGISTER_LOCK:
        if _count_capped_users(db) >= settings.max_users:
            raise api_error(
                status.HTTP_403_FORBIDDEN,
                "user_limit_reached",
                "Registration is closed: the user limit has been reached.",
            )

        exists = db.scalar(select(User).where(func.lower(User.email) == email))
        if exists:
            raise api_error(
                status.HTTP_409_CONFLICT,
                "email_already_registered",
                "Email already registered",
            )

        business = Business(
            name=payload.business_name.strip(),
            alert_email=str(payload.alert_email) if payload.alert_email else None,
        )
        db.add(business)
        try:
            db.flush()
            user = User(
                business_id=business.id,
                email=email,
                password_hash=hash_password(payload.password),
            )
            db.add(user)
            db.commit()
        except IntegrityError:
            db.rollback()
            raise api_error(
                status.HTTP_409_CONFLICT,
                "email_already_registered",
                "Email already registered",
            ) from None

        db.refresh(user)
        db.refresh(business)
        return _token_response(user, business)


@router.post("/login", response_model=TokenOut)
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    """Authenticate an existing user."""
    email = payload.email.strip().lower()
    keys = _rate_limit_keys(request, email)
    if _is_limited(_login_limiter, keys):
        raise _too_many()

    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        _record_failures(_login_limiter, keys)
        raise api_error(status.HTTP_401_UNAUTHORIZED, "invalid_credentials", _GENERIC_LOGIN_ERROR)

    business = db.get(Business, user.business_id)
    if business is None:
        _record_failures(_login_limiter, keys)
        raise api_error(status.HTTP_401_UNAUTHORIZED, "invalid_credentials", _GENERIC_LOGIN_ERROR)

    # A successful login clears this email's failure budget.
    _login_limiter.reset(f"email:{email}")
    return _token_response(user, business)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    """Return the authenticated user (used by the account settings page)."""
    return user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Change the current user's password after verifying the current one."""
    if not verify_password(payload.current_password, user.password_hash):
        raise api_error(
            status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Current password is incorrect."
        )
    _enforce_password_length(payload.new_password)
    user.password_hash = hash_password(payload.new_password)
    # Any outstanding reset tokens become invalid after a password change.
    db.query(PasswordResetToken).filter(PasswordResetToken.user_id == user.id).delete()
    db.commit()


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete the account and all of its data.

    A sole owner takes the whole business with them (mentions, threads, alerts,
    keywords and sources cascade away); a shared business only loses the user.
    """
    business = db.get(Business, user.business_id)
    if business is not None and len(business.users) <= 1:
        db.delete(business)
    else:
        db.delete(user)
    db.commit()


@router.post("/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(
    payload: PasswordResetRequestIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Email a reset link when the account exists. Never reveals whether it does."""
    email = payload.email.strip().lower()
    keys = _rate_limit_keys(request, email)
    if _is_limited(_reset_limiter, keys):
        raise _too_many()
    _record_failures(_reset_limiter, keys)

    settings = get_settings()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is not None:
        raw, token_hash = generate_reset_token()
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=token_hash,
                expires_at=utcnow() + timedelta(minutes=settings.password_reset_expire_minutes),
            )
        )
        db.commit()

        base = settings.public_base_url.rstrip("/")
        link = f"{base}/login?reset_token={raw}"
        send_email(
            to=user.email,
            subject=f"{settings.app_name} password reset",
            body=(
                f"Someone asked to reset the password for your {settings.app_name} account.\n\n"
                f"Open this link to choose a new password: {link}\n\n"
                f"The link expires in {settings.password_reset_expire_minutes} minutes. "
                "If you did not request this, you can ignore this email."
            ),
        )

    # Same response whether or not the account exists (no user enumeration).
    return {"status": "ok"}


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_password_reset(payload: PasswordResetConfirmIn, db: Session = Depends(get_db)) -> None:
    """Set a new password using a valid, unexpired, single-use reset token."""
    _enforce_password_length(payload.new_password)

    token_hash = hash_token(payload.token)
    record = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    )
    now = datetime.now(timezone.utc)
    expires = record.expires_at if record is not None else None
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)

    if record is None or record.used_at is not None or expires is None or expires <= now:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "invalid_reset_token",
            "This password reset link is invalid or has expired.",
        )

    user = db.get(User, record.user_id)
    if user is None:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "invalid_reset_token",
            "This password reset link is invalid or has expired.",
        )

    user.password_hash = hash_password(payload.new_password)
    record.used_at = now
    db.commit()
