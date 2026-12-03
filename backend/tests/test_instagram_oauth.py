"""Instagram Business Login OAuth tests (no network: httpx is stubbed).

Covers the direct Instagram login flow: the authorize URL (no Facebook Page linkage
and no ``config_id``), the short-lived token exchange, the long-lived token
exchange, account resolution, and the connect/callback endpoints.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Business, SocialConnection
from app.services import instagram

REDIRECT_URI = "https://sentriopulse.com/api/v1/social/instagram/callback"


@pytest.fixture
def meta(monkeypatch: pytest.MonkeyPatch):
    """Configure the centralized Meta app credentials on the cached settings."""
    settings = get_settings()
    monkeypatch.setattr(settings, "meta_app_id", "1234567890")
    monkeypatch.setattr(settings, "meta_app_secret", "app-secret")
    monkeypatch.setattr(settings, "meta_redirect_uri", REDIRECT_URI)
    monkeypatch.setattr(settings, "public_base_url", "https://sentriopulse.com")
    return settings


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


# --------------------------------------------------------------------------- authorize URL
def test_oauth_url_uses_direct_instagram_login(meta) -> None:
    url = instagram.oauth_url("state-token")
    assert url is not None
    parsed = urlparse(url)
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == instagram._OAUTH_DIALOG
    params = parse_qs(parsed.query)
    assert params["client_id"] == ["1234567890"]
    assert params["redirect_uri"] == [REDIRECT_URI]
    assert params["state"] == ["state-token"]
    assert params["response_type"] == ["code"]
    assert params["scope"] == ["instagram_business_basic,instagram_business_manage_comments"]


def test_oauth_url_has_no_facebook_or_config_id(meta) -> None:
    url = instagram.oauth_url("state-token")
    assert url is not None
    assert "facebook.com" not in url
    assert "config_id" not in url


def test_oauth_url_is_none_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "meta_app_id", None)
    monkeypatch.setattr(settings, "meta_app_secret", None)
    assert instagram.oauth_url("state-token") is None
    assert instagram.configured() is False


# --------------------------------------------------------------------------- state
def test_state_round_trips_the_business_id(meta) -> None:
    token = instagram.encode_state(4242)
    assert instagram.decode_state(token) == 4242


def test_decode_state_rejects_garbage(meta) -> None:
    assert instagram.decode_state("not-a-jwt") is None


# --------------------------------------------------------------------------- token exchange
def test_exchange_code_posts_form_data(meta, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    def fake_post(url, data=None, timeout=None):
        captured["url"] = url
        captured["data"] = data
        return _FakeResponse({"access_token": "short-token", "user_id": "17841400000000000"})

    monkeypatch.setattr(instagram.httpx, "post", fake_post)
    result = instagram.exchange_code("the-code")

    assert captured["url"] == instagram._TOKEN_URL
    assert captured["url"] == "https://api.instagram.com/oauth/access_token"
    assert captured["data"]["grant_type"] == "authorization_code"
    assert captured["data"]["code"] == "the-code"
    assert captured["data"]["redirect_uri"] == REDIRECT_URI
    assert captured["data"]["client_id"] == "1234567890"
    assert captured["data"]["client_secret"] == "app-secret"
    assert result == {"access_token": "short-token", "user_id": "17841400000000000"}


def test_exchange_code_returns_none_on_error(meta, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instagram.httpx, "post", lambda *a, **k: _FakeResponse({}, status_code=400))
    assert instagram.exchange_code("the-code") is None


# --------------------------------------------------------------------------- long-lived token
def test_long_lived_token_uses_ig_exchange(meta, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    def fake_get(url, params=None, timeout=None):
        captured["url"] = url
        captured["params"] = params
        return _FakeResponse({"access_token": "long-token", "expires_in": 5184000})

    monkeypatch.setattr(instagram.httpx, "get", fake_get)
    result = instagram.long_lived_token("short-token")

    assert captured["url"] == instagram._LONG_LIVED_URL
    assert captured["url"] == "https://graph.instagram.com/access_token"
    assert captured["params"]["grant_type"] == "ig_exchange_token"
    assert captured["params"]["access_token"] == "short-token"
    assert captured["params"]["client_secret"] == "app-secret"
    assert result == {"access_token": "long-token", "expires_in": 5184000}


# --------------------------------------------------------------------------- account resolution
def test_resolve_account_reads_me_without_page_lookup(
    meta, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {}

    def fake_get(url, params=None, timeout=None):
        captured["url"] = url
        captured["params"] = params
        return _FakeResponse({"id": "17841400000000000", "username": "acme.cafe"})

    monkeypatch.setattr(instagram.httpx, "get", fake_get)
    account = instagram.resolve_account("17841400000000000", "long-token")

    assert captured["url"] == f"{instagram._GRAPH.format(version='v21.0')}/me"
    assert captured["params"]["fields"] == "id,username"
    assert captured["params"]["access_token"] == "long-token"
    assert account == {"ig_user_id": "17841400000000000", "username": "acme.cafe"}


def test_resolve_account_falls_back_to_token_user_id(meta, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instagram.httpx, "get", lambda *a, **k: _FakeResponse({}))
    account = instagram.resolve_account("17841400000000000", "long-token")
    assert account == {"ig_user_id": "17841400000000000", "username": None}


# --------------------------------------------------------------------------- endpoints
def test_connect_endpoint_returns_direct_instagram_url(
    client, auth: dict[str, str], meta
) -> None:
    response = client.get("/api/v1/social/instagram/connect", headers=auth)
    assert response.status_code == 200, response.text
    url = response.json()["url"]
    assert url.startswith("https://api.instagram.com/oauth/authorize?")
    parsed = parse_qs(urlparse(url).query)
    assert parsed["scope"] == ["instagram_business_basic,instagram_business_manage_comments"]
    assert "config_id" not in parsed
    assert instagram.decode_state(parsed["state"][0]) is not None


def test_callback_completes_the_flow(
    client, db: Session, auth: dict[str, str], meta, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_post(url, data=None, timeout=None):
        return _FakeResponse({"access_token": "short-token", "user_id": "17841400000000000"})

    def fake_get(url, params=None, timeout=None):
        if url == instagram._LONG_LIVED_URL:
            return _FakeResponse({"access_token": "long-token", "expires_in": 5184000})
        return _FakeResponse({"id": "17841400000000000", "username": "acme.cafe"})

    monkeypatch.setattr(instagram.httpx, "post", fake_post)
    monkeypatch.setattr(instagram.httpx, "get", fake_get)

    business = Business(name="Acme Coffee")
    db.add(business)
    db.commit()
    state = instagram.encode_state(business.id)

    response = client.get(
        f"/api/v1/social/instagram/callback?code=the-code&state={state}",
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["location"].endswith("/settings?instagram=connected")

    connection = db.scalar(
        select(SocialConnection).where(SocialConnection.business_id == business.id)
    )
    assert connection is not None
    assert connection.external_account_id == "17841400000000000"
    assert connection.username == "acme.cafe"
    assert connection.access_token == "long-token"
    assert connection.token_expires_at is not None


def test_callback_rejects_a_bad_state(client, meta) -> None:
    response = client.get(
        "/api/v1/social/instagram/callback?code=the-code&state=garbage",
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["location"].endswith("/settings?instagram=error")
