"""Identity binding and delegated-capability regression tests."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.requests import Request
import jwt

from app import auth
from app.config import Settings
from app.db.models import User, UserIdentity
from tests.helpers import FakeResult, FakeSession


def key_user(*scopes):
    return auth.AuthUser(
        id=uuid4(), subject="api_key:test", credential_type="api_key",
        claims={"api_key_id": "test", "scopes": list(scopes)},
    )


def request(method, path):
    return Request({"type": "http", "method": method, "path": path, "headers": []})


@pytest.mark.parametrize("scope", ["read", "memory:read"])
def test_read_keys_cannot_mutate_or_create_credentials(scope):
    user = key_user(scope)
    auth.enforce_request_scope(request("POST", "/memory/search"), user)
    auth.enforce_request_scope(request("POST", "/storage/download-url"), user)
    for method, path in [
        ("POST", "/upload/ingest"), ("PUT", "/settings"),
        ("DELETE", "/timeline/items/123"), ("POST", "/devices/pair"),
        ("GET", "/settings/api-keys"), ("POST", "/settings/api-keys"),
    ]:
        with pytest.raises(HTTPException) as exc:
            auth.enforce_request_scope(request(method, path), user)
        assert exc.value.status_code == 403


@pytest.mark.parametrize("scope", ["write", "memory:write"])
def test_write_keys_cannot_mint_or_revoke_keys(scope):
    user = key_user(scope)
    auth.require_scope(user, "memory:write")
    with pytest.raises(HTTPException):
        auth.enforce_request_scope(request("POST", "/settings/api-keys"), user)
    with pytest.raises(HTTPException):
        auth.enforce_request_scope(request("DELETE", "/settings/api-keys/123"), user)


def test_empty_scopes_do_not_get_implicit_read_or_write():
    for scope in ("memory:read", "memory:write"):
        with pytest.raises(HTTPException):
            auth.require_scope(key_user(), scope)


def test_capture_only_key_cannot_correct_delete_pair_or_reconfigure():
    user = key_user("memory:write")
    auth.enforce_request_scope(request("POST", "/upload/ingest"), user)
    auth.enforce_request_scope(request("POST", "/memory/ingest"), user)
    for method, path in [
        ("DELETE", "/timeline/items/123"), ("PATCH", "/timeline/episodes/123"),
        ("POST", "/devices/pair"), ("PUT", "/settings"),
        ("POST", "/chat"), ("POST", "/integrations/google/photos/disconnect"),
    ]:
        with pytest.raises(HTTPException) as exc:
            auth.enforce_request_scope(request(method, path), user)
        assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_first_login_precheck_accepts_exact_concurrent_binding():
    user = User(id=uuid4(), email="person@example.test")
    binding = UserIdentity(user_id=user.id, issuer="https://issuer.example/", subject="subject-a")
    session = IdentitySession(results=[FakeResult(), FakeResult(scalar=user), FakeResult(scalar=binding)], existing_users=[user])
    assert (await auth._ensure_oidc_user(session, oidc_payload())).id == user.id


def test_default_settings_enable_auth_and_disable_bypass_and_capture():
    settings = Settings(_env_file=None, redis_url="redis://localhost", qdrant_url="http://localhost", auth_enabled=True, allow_insecure_dev_auth=False)
    assert settings.auth_enabled is True
    assert settings.allow_insecure_dev_auth is False
    assert settings.text_capture_enabled is False
    assert settings.mcp_text_capture_enabled is False


@pytest.mark.asyncio
async def test_disabling_auth_requires_explicit_development_opt_in(monkeypatch):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(auth_enabled=False, allow_insecure_dev_auth=False))
    with pytest.raises(HTTPException) as exc:
        await auth.get_current_user(credentials=None, session=FakeSession())
    assert exc.value.status_code == 503


class IdentitySession(FakeSession):
    async def flush(self):
        pass


def oidc_payload(**overrides):
    return {"iss": "https://issuer.example/", "sub": "subject-a", "email": "person@example.test", "email_verified": True, **overrides}


@pytest.mark.asyncio
async def test_existing_email_is_not_automatic_account_link():
    existing = User(id=uuid4(), email="person@example.test")
    session = IdentitySession(results=[FakeResult(), FakeResult(scalar=existing)])
    with pytest.raises(HTTPException) as exc:
        await auth._ensure_oidc_user(session, oidc_payload())
    assert exc.value.status_code == 409
    assert session.added == []


@pytest.mark.asyncio
async def test_uuid_subject_does_not_claim_user_with_that_uuid():
    victim_id = uuid4()
    session = IdentitySession()
    user = await auth._ensure_oidc_user(session, oidc_payload(sub=str(victim_id), email_verified=False))
    assert user.id != victim_id
    assert user.email is None
    identity = next(item for item in session.added if isinstance(item, UserIdentity))
    assert identity.user_id == user.id
    assert identity.subject == str(victim_id)


@pytest.mark.asyncio
async def test_identity_binding_wins_over_changed_email():
    existing = User(id=uuid4(), email="old@example.test")
    identity = UserIdentity(user_id=existing.id, issuer="https://issuer.example/", subject="subject-a")
    session = IdentitySession(results=[FakeResult(scalar=identity)], existing_users=[existing])
    user = await auth._ensure_oidc_user(session, oidc_payload(email="other@example.test"))
    assert user.id == existing.id
    assert user.email == "old@example.test"
    assert session.added == []


def test_same_subject_at_different_issuers_is_distinct():
    assert auth._subject_to_uuid("one", "https://a/") != auth._subject_to_uuid("one", "https://b/")


def test_database_credentials_are_not_interpolated_into_url(monkeypatch):
    from app.db import session as db_session
    config = SimpleNamespace(postgres_user="user@example", postgres_password="p@ss:/#?word", postgres_host="localhost", postgres_port=5432, postgres_db="memories")
    monkeypatch.setattr(db_session, "get_settings", lambda: config)
    monkeypatch.setattr(db_session, "create_async_engine", lambda url, **kwargs: url)
    url = db_session.build_async_engine()
    assert url.username == config.postgres_user
    assert url.password == config.postgres_password
    assert url.host == "localhost"


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{"sub": ""}, {"sub": None}, {"iss": ""}, {"iss": None}])
async def test_missing_identity_claims_rejected(payload):
    with pytest.raises(HTTPException) as exc:
        await auth._ensure_oidc_user(IdentitySession(), oidc_payload(**payload))
    assert exc.value.status_code == 401


@pytest.mark.parametrize("missing", ["exp", "iss", "sub"])
def test_oidc_verifier_requires_identity_and_expiration(monkeypatch, missing):
    verifier = auth.OIDCVerifier("https://issuer.example/jwks", "https://issuer.example/", "omni", ["HS256"], 0)
    secret = "synthetic-signing-key-for-unit-tests-only-12345"
    monkeypatch.setattr(verifier._jwk_client, "get_signing_key_from_jwt", lambda token: SimpleNamespace(key=secret))
    payload = {"exp": 4_102_444_800, "iss": "https://issuer.example/", "sub": "subject", "aud": "omni"}
    del payload[missing]
    token = jwt.encode(payload, secret, algorithm="HS256")
    with pytest.raises(jwt.InvalidTokenError):
        verifier.decode(token)


@pytest.mark.asyncio
async def test_new_identity_waits_while_legacy_accounts_are_unbound(monkeypatch):
    """An upgrade must not silently fork an existing user into an empty account."""
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(
        oidc_email_claim="email", oidc_name_claim="name", oidc_legacy_review_complete=False,
    ))
    legacy_user_id = uuid4()
    # identity lookup -> none; legacy-unbound probe -> one legacy user id
    session = IdentitySession(results=[FakeResult(), FakeResult(scalar=legacy_user_id)])
    with pytest.raises(HTTPException) as exc:
        await auth._ensure_oidc_user(session, oidc_payload(email_verified=False))
    assert exc.value.status_code == 409
    assert "bind_oidc_identity" in exc.value.detail
    assert session.added == []


@pytest.mark.asyncio
async def test_operator_can_allow_new_identities_after_legacy_review(monkeypatch):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(
        oidc_email_claim="email", oidc_name_claim="name", oidc_legacy_review_complete=True,
    ))
    session = IdentitySession(results=[FakeResult()])
    user = await auth._ensure_oidc_user(session, oidc_payload(email_verified=False))
    assert any(isinstance(item, UserIdentity) for item in session.added)
    assert user.email is None


@pytest.mark.asyncio
async def test_disabled_auth_error_names_the_required_settings(monkeypatch):
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(auth_enabled=False, allow_insecure_dev_auth=False))
    with pytest.raises(HTTPException) as exc:
        await auth.get_current_user(credentials=None, session=FakeSession())
    assert "ALLOW_INSECURE_DEV_AUTH" in exc.value.detail
