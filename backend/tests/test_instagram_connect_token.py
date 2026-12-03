"""Instagram manual access-token connect endpoint tests (no network: httpx stubbed).

Covers ``POST /social/instagram/connect-token``: it exchanges the pasted token for a
long-lived one, resolves the linked Instagram Business Account, and upserts the
connection the same way the OAuth callback does.
"""

from __future__ import annotations

from urllib.parse import urlparse

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import SocialConnection
from app.services import instagram

REDIRECT_URI = "https://sentriopulse.com/api/v1/social/instagram/callback"


@pytest.fixture
def meta(monkeypatch: pytest.MonkeyPatch):
    """Configure the centralized Meta app credentials on the cached settings."""
    settings = get_settings()
    monkeypatch.setattr(settings, "meta_app_id", "1234567890")
    monkeypatch.setattr(settings, "meta_app_secret", "app-secret")
    monkeypatch.setattr(settings, "meta_redirect_uri", REDIRECT_URI)
    return settings


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


def _graph_stub(accounts: list[dict]):
    """A fake ``httpx.get`` that answers the Graph calls the connect flow makes."""

    def fake_get(url, params=None, timeout=None):
        path = urlparse(url).path
        if path.endswith("/oauth/access_token"):
            return _FakeResponse({"access_token": "long-token", "expires_in": 5184000})
        if path.endswith("/me/accounts"):
            return _FakeResponse({"data": accounts})
        if path.endswith("/page-1"):
            return _FakeResponse({"instagram_business_account": {"id": "17841400"}})
        if path.endswith("/17841400"):
            return _FakeResponse({"id": "17841400", "username": "acme.cafe"})
        return _FakeResponse({}, status_code=404)

    return fake_get


PAGE = {"id": "page-1", "name": "Acme", "access_token": "page-token"}


def test_connect_token_saves_the_long_lived_connection(
    client, db: Session, auth: dict[str, str], meta, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instagram.httpx, "get", _graph_stub([PAGE]))

    response = client.post(
        "/api/v1/social/instagram/connect-token",
        headers=auth,
        json={"access_token": "short-token"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["connected"] is True
    assert body["username"] == "acme.cafe"
    assert body["account_id"] == "17841400"

    connection = db.scalar(select(SocialConnection))
    assert connection is not None
    assert connection.external_account_id == "17841400"
    assert connection.username == "acme.cafe"
    assert connection.access_token == "long-token"
    assert connection.token_expires_at is not None


def test_connect_token_rejects_a_token_without_an_instagram_account(
    client, auth: dict[str, str], meta, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instagram.httpx, "get", _graph_stub([]))  # no Pages at all

    response = client.post(
        "/api/v1/social/instagram/connect-token",
        headers=auth,
        json={"access_token": "short-token"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "instagram_no_account"


def test_connect_token_requires_instagram_to_be_configured(
    client, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "meta_app_id", None)
    monkeypatch.setattr(settings, "meta_app_secret", None)

    response = client.post(
        "/api/v1/social/instagram/connect-token",
        headers=auth,
        json={"access_token": "short-token"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "instagram_not_configured"


def test_connect_token_requires_authentication(client, meta) -> None:
    response = client.post(
        "/api/v1/social/instagram/connect-token",
        json={"access_token": "short-token"},
    )
    assert response.status_code in (401, 403)


def test_connect_token_rejects_an_empty_token(client, auth: dict[str, str], meta) -> None:
    response = client.post(
        "/api/v1/social/instagram/connect-token",
        headers=auth,
        json={"access_token": ""},
    )
    assert response.status_code == 422
