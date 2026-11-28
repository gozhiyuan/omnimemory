"""Regression tests for the object signing and ingest authorization boundary."""

from datetime import date
from uuid import UUID

import pytest
from app.auth import AuthUser, get_current_user
from app.db.session import get_session
from app.db.storage_models import UploadObject
from app.main import app
from app.routes import storage as storage_module
from app.routes import upload as upload_module
from app.storage_access import upload_prefix, validate_object_key
from fastapi import HTTPException
from fastapi.testclient import TestClient

from tests.helpers import FakeResult, FakeSession, FakeStorage, override_get_session

USER_ID = UUID("12345678-1234-5678-1234-567812345678")


def configure(session, monkeypatch, *, scopes=None):
    claims = {"api_key_id": "test-key", "scopes": scopes} if scopes is not None else None
    user = AuthUser(id=USER_ID, subject="api_key:test-key" if scopes is not None else "test", claims=claims)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_session] = override_get_session(session)
    provider = FakeStorage()
    monkeypatch.setattr(storage_module, "get_storage_provider", lambda: provider)
    return TestClient(app)


@pytest.mark.parametrize("prefix", [None, "uploads", "uploads/ui", "avatars"])
def test_upload_url_is_reserved_for_authenticated_owner(monkeypatch, prefix):
    session = FakeSession()
    client = configure(session, monkeypatch)
    response = client.post("/storage/upload-url", json={
        "filename": "../../photo.jpg", "content_type": "image/jpeg", "prefix": prefix,
        "path_date": date(2026, 11, 28).isoformat(),
    })
    assert response.status_code == 200
    key = response.json()["key"]
    assert key.startswith(f"users/{USER_ID}/{prefix or 'uploads'}/2026/11/28/")
    assert key.endswith("-photo.jpg")
    assert ".." not in key
    assert session.committed
    reservation, = [obj for obj in session.added if isinstance(obj, UploadObject)]
    assert reservation.storage_key == key
    assert reservation.user_id == USER_ID
    assert reservation.purpose == ("avatars" if prefix == "avatars" else "uploads")


@pytest.mark.parametrize("prefix", ["users/other/uploads", "../uploads", "/uploads", "uploads/../avatars", "https://host", "derived"])
def test_upload_rejects_arbitrary_namespace(monkeypatch, prefix):
    session = FakeSession()
    response = configure(session, monkeypatch).post("/storage/upload-url", json={
        "filename": "photo.jpg", "content_type": "image/jpeg", "prefix": prefix,
    })
    assert response.status_code == 422
    assert not session.added
    assert not session.committed


def test_download_checks_database_before_using_signer(monkeypatch):
    session = FakeSession(results=[FakeResult(scalar=None)])
    client = configure(session, monkeypatch)
    monkeypatch.setattr(storage_module, "get_storage_provider", lambda: pytest.fail("Unauthorized object reached signer"))
    response = client.post("/storage/download-url", json={"key": f"users/{USER_ID}/uploads/unregistered.jpg"})
    assert response.status_code == 404
    assert response.json()["detail"] == "Storage object not found"


def test_download_preserves_owned_legacy_keys(monkeypatch):
    client = configure(FakeSession(results=[FakeResult(scalar=True)]), monkeypatch)
    response = client.post("/storage/download-url", json={"key": "uploads/ui/legacy.jpg"})
    assert response.status_code == 200
    assert response.json()["key"] == "uploads/ui/legacy.jpg"


@pytest.mark.parametrize("endpoint,payload", [
    ("/storage/upload-url", {"filename": "photo.jpg", "content_type": "image/jpeg"}),
    ("/upload/ingest", {"storage_key": "uploads/ui/legacy.jpg", "item_type": "photo"}),
    ("/upload/ingest/batch", {"items": [{"storage_key": "uploads/ui/legacy.jpg", "item_type": "photo"}]}),
])
def test_read_only_key_cannot_upload_or_ingest(monkeypatch, endpoint, payload):
    session = FakeSession()
    client = configure(session, monkeypatch, scopes=["read"])
    monkeypatch.setattr(upload_module.process_item, "delay", lambda *_: pytest.fail("Read-only key queued processing"))
    response = client.post(endpoint, json=payload)
    assert response.status_code == 403
    assert not session.committed


def test_read_only_key_can_download_owned_object(monkeypatch):
    client = configure(FakeSession(results=[FakeResult(scalar=True)]), monkeypatch, scopes=["memory:read"])
    assert client.post("/storage/download-url", json={"key": "uploads/ui/legacy.jpg"}).status_code == 200


def test_forged_ingest_is_not_persisted_or_queued(monkeypatch):
    session = FakeSession(results=[FakeResult(scalar=None)])
    client = configure(session, monkeypatch)
    monkeypatch.setattr(upload_module.process_item, "delay", lambda *_: pytest.fail("Unauthorized reference queued processing"))
    response = client.post("/upload/ingest", json={
        "storage_key": f"users/{USER_ID}/uploads/not-reserved.jpg", "item_type": "photo",
    })
    assert response.status_code == 404
    assert not session.added
    assert not session.committed


@pytest.mark.parametrize("key", [
    "", "../other.jpg", "/uploads/photo.jpg", "uploads/./photo.jpg", "uploads//photo.jpg",
    "uploads/%2e%2e/photo.jpg", "http://169.254.169.254/latest", "uploads\\other.jpg",
    "uploads/a.jpg?secret", "uploads/a.jpg#fragment", "uploads/a\x00.jpg", "uploads/a\n.jpg",
])
def test_ambiguous_or_remote_keys_are_rejected(key):
    with pytest.raises(HTTPException) as error:
        validate_object_key(key)
    assert error.value.status_code == 422


def test_relative_upload_label_never_changes_owner():
    assert upload_prefix(USER_ID, "uploads/ui") == f"users/{USER_ID}/uploads/ui"
