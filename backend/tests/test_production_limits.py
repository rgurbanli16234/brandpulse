"""Production-launch behaviour: caps, invites, limits, lock, rate limits, accounts.

Each test overrides ``get_settings()`` in place and restores it afterwards, so the
suite stays deterministic on a small, fixed configuration.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import get_settings
from app.models import Business, Mention, PasswordResetToken, User
from app.security import generate_reset_token, hash_token
from app.services import backup as backup_service
from app.services.ingest_guard import exclusive_ingest
from tests.conftest import DEFAULT_PASSWORD, register_business

API = "/api/v1"


@pytest.fixture
def settings() -> Iterator[object]:
    """Mutate settings in place, then restore every field afterwards."""
    current = get_settings()
    snapshot = current.model_dump()
    try:
        yield current
    finally:
        for key, value in snapshot.items():
            setattr(current, key, value)


def _register(client: TestClient, email: str, *, invite: str | None = None, password: str = DEFAULT_PASSWORD):
    payload = {"business_name": "Cap Co", "email": email, "password": password}
    if invite is not None:
        payload["invite_code"] = invite
    return client.post(f"{API}/auth/register", json=payload)


# --------------------------------------------------------------------------- user cap
def test_registration_blocked_at_max_users(client: TestClient, settings) -> None:
    settings.max_users = 2
    assert _register(client, "one@example.com").status_code == 201
    assert _register(client, "two@example.com").status_code == 201

    blocked = _register(client, "three@example.com")
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "user_limit_reached"


def test_seed_account_does_not_count_toward_cap(client: TestClient, settings, db) -> None:
    settings.max_users = 1
    settings.seed_account_email = "owner@brandpulse.app"

    business = Business(name="Owner Demo")
    db.add(business)
    db.flush()
    db.add(User(business_id=business.id, email="owner@brandpulse.app", password_hash="x"))
    db.commit()

    # The only "counted" seat is free again, so a normal registration still works.
    assert _register(client, "customer@example.com").status_code == 201


# --------------------------------------------------------------------------- invite code
def test_invite_code_is_required_when_configured(client: TestClient, settings) -> None:
    settings.invite_code = "let-me-in"

    missing = _register(client, "a@example.com")
    assert missing.status_code == 403
    assert missing.json()["detail"]["code"] == "invalid_invite_code"

    wrong = _register(client, "a@example.com", invite="nope")
    assert wrong.status_code == 403

    good = _register(client, "a@example.com", invite="let-me-in")
    assert good.status_code == 201


def test_registration_open_without_invite_code(client: TestClient, settings) -> None:
    settings.invite_code = None
    assert _register(client, "open@example.com").status_code == 201


# --------------------------------------------------------------------------- rate limits
def test_login_rate_limit_after_ten_failures(client: TestClient, settings) -> None:
    register_business(client)
    settings.auth_rate_limit_attempts = 10

    for _ in range(10):
        assert client.post(
            f"{API}/auth/login", json={"email": "owner@example.com", "password": "wrong"}
        ).status_code == 401

    blocked = client.post(
        f"{API}/auth/login", json={"email": "owner@example.com", "password": "wrong"}
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "too_many_attempts"


def test_register_rate_limit_on_repeated_bad_invite(client: TestClient, settings) -> None:
    settings.invite_code = "let-me-in"
    settings.auth_rate_limit_attempts = 10

    for index in range(10):
        assert _register(client, f"x{index}@example.com", invite="nope").status_code == 403

    blocked = _register(client, "x999@example.com", invite="nope")
    assert blocked.status_code == 429


# --------------------------------------------------------------------------- password lifecycle
def test_password_reset_request_never_enumerates(client: TestClient) -> None:
    register_business(client)
    existing = client.post(f"{API}/auth/password-reset/request", json={"email": "owner@example.com"})
    missing = client.post(f"{API}/auth/password-reset/request", json={"email": "nobody@example.com"})
    assert existing.status_code == 202
    assert missing.status_code == 202
    assert existing.json() == missing.json()


def test_password_reset_confirm_is_single_use(client: TestClient, db) -> None:
    register_business(client)
    user = db.scalar(select(User).where(User.email == "owner@example.com"))
    raw, token_hash = generate_reset_token()
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    db.commit()

    ok = client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": raw, "new_password": "brand-new-pass"},
    )
    assert ok.status_code == 204
    assert client.post(
        f"{API}/auth/login", json={"email": "owner@example.com", "password": "brand-new-pass"}
    ).status_code == 200

    reused = client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": raw, "new_password": "another-pass"},
    )
    assert reused.status_code == 400
    assert reused.json()["detail"]["code"] == "invalid_reset_token"


def test_password_reset_rejects_expired_token(client: TestClient, db) -> None:
    register_business(client)
    user = db.scalar(select(User).where(User.email == "owner@example.com"))
    raw = "expired-token"
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(raw),
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    db.commit()

    response = client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": raw, "new_password": "brand-new-pass"},
    )
    assert response.status_code == 400


def test_change_password_and_login(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        f"{API}/auth/change-password",
        headers=auth,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "changed-pass-1"},
    )
    assert response.status_code == 204
    assert client.post(
        f"{API}/auth/login", json={"email": "owner@example.com", "password": "changed-pass-1"}
    ).status_code == 200


def test_change_password_rejects_short_password(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        f"{API}/auth/change-password",
        headers=auth,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "short"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "password_too_short"


def test_delete_account_removes_all_data(client: TestClient, auth: dict[str, str], seeded: None) -> None:
    assert client.get(f"{API}/mentions", headers=auth).json()
    assert client.delete(f"{API}/auth/me", headers=auth).status_code == 204

    # The token still decodes, but the user (and its data) is gone.
    assert client.get(f"{API}/mentions", headers=auth).status_code == 401
    assert client.post(
        f"{API}/auth/login", json={"email": "owner@example.com", "password": DEFAULT_PASSWORD}
    ).status_code == 401


# --------------------------------------------------------------------------- per-business limits
def test_mention_limit_is_enforced(client: TestClient, auth: dict[str, str], settings) -> None:
    settings.limit_mentions_per_business = 1
    assert client.post(f"{API}/mentions/manual", headers=auth, json={"text": "first mention here"}).status_code == 201

    blocked = client.post(f"{API}/mentions/manual", headers=auth, json={"text": "second mention now"})
    assert blocked.status_code == 400
    assert blocked.json()["detail"]["code"] == "mention_limit_reached"


def test_keyword_limit_is_enforced(client: TestClient, auth: dict[str, str], settings) -> None:
    settings.max_keywords = 1
    assert client.post(f"{API}/keywords", headers=auth, json={"term": "one", "type": "brand"}).status_code == 201

    blocked = client.post(f"{API}/keywords", headers=auth, json={"term": "two", "type": "brand"})
    assert blocked.status_code == 400
    assert blocked.json()["detail"]["code"] == "keyword_limit_reached"


def test_source_limit_is_enforced(client: TestClient, auth: dict[str, str], settings) -> None:
    settings.max_sources = 1
    assert client.post(f"{API}/sources", headers=auth, json={"type": "rss"}).status_code == 201

    blocked = client.post(f"{API}/sources", headers=auth, json={"type": "csv"})
    assert blocked.status_code == 400
    assert blocked.json()["detail"]["code"] == "source_limit_reached"


# --------------------------------------------------------------------------- CSV limits + lock
def _upload(client: TestClient, auth: dict[str, str], content: str):
    return client.post(
        f"{API}/mentions/upload-csv",
        headers=auth,
        files={"file": ("mentions.csv", content.encode("utf-8"), "text/csv")},
    )


def test_csv_row_limit(client: TestClient, auth: dict[str, str], settings) -> None:
    settings.csv_max_rows = 1
    content = "text\nfirst row here\nsecond row here\n"
    response = _upload(client, auth, content)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "csv_too_many_rows"


def test_csv_size_limit(client: TestClient, auth: dict[str, str], settings) -> None:
    settings.csv_max_bytes = 10
    response = _upload(client, auth, "text\nthis row is definitely longer than ten bytes\n")
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "csv_too_large"


def test_only_one_import_at_a_time(client: TestClient, auth: dict[str, str]) -> None:
    with exclusive_ingest():
        response = _upload(client, auth, "text\nbusy import attempt\n")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ingest_busy"


# --------------------------------------------------------------------------- tenant isolation
def test_one_user_cannot_read_or_change_anothers_data(client: TestClient) -> None:
    first = register_business(client, email="first@example.com", business_name="First")
    second = register_business(client, email="second@example.com", business_name="Second")

    created = client.post(
        f"{API}/mentions/manual",
        headers=first,
        json={"text": "Acme double charged my credit card and support never replied"},
    )
    assert created.status_code == 201
    thread_id = created.json()["thread_id"]
    assert thread_id is not None

    # The second business sees none of it and cannot read or change the thread.
    assert client.get(f"{API}/mentions", headers=second).json() == []
    assert client.get(f"{API}/threads/{thread_id}", headers=second).status_code == 404
    assert client.patch(
        f"{API}/threads/{thread_id}", headers=second, json={"status": "resolved"}
    ).status_code == 404

    # The owner can still see and change it.
    assert client.get(f"{API}/threads/{thread_id}", headers=first).status_code == 200
    assert client.patch(
        f"{API}/threads/{thread_id}", headers=first, json={"status": "resolved"}
    ).status_code == 200


# --------------------------------------------------------------------------- backups
def test_backup_create_list_restore(tmp_path: Path, settings) -> None:
    # Keep the live test DB; only redirect the backups directory to a scratch folder.
    settings.data_dir = str(tmp_path)

    from app.db import Base, SessionLocal, engine, sqlite_file_path

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    real_db = sqlite_file_path(get_settings().database_url)
    assert real_db is not None and real_db.exists()

    with SessionLocal() as session:
        business = Business(name="Backup Co")
        session.add(business)
        session.flush()
        session.add(User(business_id=business.id, email="b@example.com", password_hash="x"))
        session.commit()
        business_id = business.id

    created = backup_service.create_backup()
    assert created is not None and created.is_file()
    assert [b.name for b in backup_service.list_backups()] == [created.name]

    # Add a row after the backup, then restore and confirm the backup's state wins.
    with SessionLocal() as session:
        session.add(Mention(business_id=business_id, text="added after the backup", source="manual"))
        session.commit()

    backup_service.restore_backup(created)

    with SessionLocal() as session:
        assert session.scalar(select(Mention).where(Mention.text == "added after the backup")) is None
        assert session.scalar(select(User).where(User.email == "b@example.com")) is not None


@pytest.fixture
def seeded(client: TestClient, auth: dict[str, str]) -> None:
    """Seed demo data for the current business (used by the delete-account test)."""
    response = client.post(f"{API}/demo/seed", headers=auth)
    assert response.status_code == 200
