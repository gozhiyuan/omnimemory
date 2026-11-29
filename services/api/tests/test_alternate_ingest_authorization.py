"""Alternate ingestion paths must enforce the same object ownership boundary."""

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from app.auth import AuthUser, get_current_user
from app.celery_app import celery_app
from app.config import get_settings
from app.db.models import SourceItem
from app.db.session import get_session
from app.db.storage_models import UploadObject
from app.main import app
from app.routes import devices as devices_module
from app.routes import openclaw as openclaw_module
from fastapi.testclient import TestClient

from tests.helpers import FakeResult, FakeSession, FakeStorage, install_fake_jobs, override_get_session

OWNER = UUID("12345678-1234-5678-1234-567812345678")
DEVICE_ID = UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")


def configure(session, monkeypatch, *, scopes=None):
    claims = {"api_key_id": "test", "scopes": scopes} if scopes is not None else None
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=OWNER, subject="api_key:test" if scopes is not None else "test", claims=claims,
    )
    app.dependency_overrides[get_session] = override_get_session(session)
    monkeypatch.setattr(celery_app, "send_task", lambda *_args, **_kwargs: pytest.fail("Unexpected task dispatch"))
    install_fake_jobs(monkeypatch, devices_module, openclaw_module, forbid="Unexpected job")
    return TestClient(app)


@pytest.mark.parametrize("path", ["/connection/test", "/settings", "/prompts", "/timeline/2026-11-28"])
def test_openclaw_router_is_disabled_by_default(monkeypatch, path):
    monkeypatch.setattr(get_settings(), "openclaw_enabled", False)
    response = configure(FakeSession(), monkeypatch).get(f"/api/openclaw{path}")
    assert response.status_code == 404
    assert response.json()["detail"] == "OpenClaw integration is disabled"


def test_disabled_openclaw_ingest_cannot_create_an_owned_alias(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(get_settings(), "openclaw_enabled", False)
    response = configure(session, monkeypatch).post("/api/openclaw/ingest", json={
        "storage_key": "uploads/ui/victim.jpg", "item_type": "photo",
    })
    assert response.status_code == 404
    assert not session.added
    assert not session.committed


@pytest.mark.parametrize("key,status", [
    ("uploads/ui/victim.jpg", 404),
    ("http://127.0.0.1/private", 422),
    ("uploads/../victim.jpg", 422),
])
def test_enabled_openclaw_still_rejects_foreign_and_remote_references(monkeypatch, key, status):
    session = FakeSession(results=[FakeResult(scalar=None)])
    monkeypatch.setattr(get_settings(), "openclaw_enabled", True)
    response = configure(session, monkeypatch).post("/api/openclaw/ingest", json={
        "storage_key": key, "item_type": "photo",
    })
    assert response.status_code == status
    assert not session.added
    assert not session.committed


def test_enabled_openclaw_accepts_owned_reference(monkeypatch):
    session = FakeSession(results=[FakeResult(scalar=True)])
    monkeypatch.setattr(get_settings(), "openclaw_enabled", True)
    client = configure(session, monkeypatch)
    queue = install_fake_jobs(monkeypatch, openclaw_module)
    response = client.post("/api/openclaw/ingest", json={
        "storage_key": f"users/{OWNER}/uploads/owned.jpg", "item_type": "photo",
    })
    assert response.status_code == 200
    assert session.committed
    item, = [entry for entry in session.added if isinstance(entry, SourceItem)]
    assert item.user_id == OWNER
    assert len(queue.payloads) == 1


def test_read_only_key_cannot_ingest_through_openclaw(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(get_settings(), "openclaw_enabled", True)
    response = configure(session, monkeypatch, scopes=["read"]).post("/api/openclaw/ingest", json={
        "storage_key": f"users/{OWNER}/uploads/owned.jpg", "item_type": "photo",
    })
    assert response.status_code == 403
    assert not session.added


def device_client(session, monkeypatch):
    client = configure(session, monkeypatch)
    app.dependency_overrides[devices_module._get_current_device] = lambda: SimpleNamespace(id=DEVICE_ID, user_id=OWNER)
    return client


def test_device_upload_reservation_is_bound_to_device_and_uses_fresh_keys(monkeypatch):
    session = FakeSession()
    client = device_client(session, monkeypatch)
    monkeypatch.setattr(devices_module, "get_storage_provider", lambda: FakeStorage())
    payload = {"filename": "photo.jpg", "content_type": "image/jpeg", "seq": 3, "path_date": "2026-11-28"}
    first = client.post("/devices/upload-url", json=payload)
    second = client.post("/devices/upload-url", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json()["object_key"] != second.json()["object_key"]
    for reservation in session.added:
        assert isinstance(reservation, UploadObject)
        assert reservation.user_id == OWNER
        assert reservation.device_id == DEVICE_ID
        assert reservation.device_seq == 3
        assert reservation.storage_key.startswith(f"devices/{DEVICE_ID}/2026/11/28/3-")


@pytest.mark.parametrize("key,status", [
    ("uploads/ui/victim.jpg", 404),
    (f"devices/{uuid4()}/foreign.jpg", 404),
    (f"devices/{DEVICE_ID}/not-reserved.jpg", 404),
    (f"devices/{DEVICE_ID}/../victim.jpg", 422),
    ("http://127.0.0.1/private", 422),
])
def test_device_cannot_alias_any_object_without_its_own_reservation(monkeypatch, key, status):
    session = FakeSession(results=[FakeResult(scalar=None), FakeResult(scalar=None)])
    response = device_client(session, monkeypatch).post("/devices/ingest", json={"object_key": key, "seq": 3})
    assert response.status_code == status
    assert not session.added
    assert not session.committed


def test_device_ingest_uses_owned_reservation(monkeypatch):
    # No earlier item for this sequence, no forgotten tombstone, then the reservation.
    session = FakeSession(results=[FakeResult(scalar=None), FakeResult(scalar=None), FakeResult(scalar=SimpleNamespace())])
    client = device_client(session, monkeypatch)
    queue = install_fake_jobs(monkeypatch, devices_module)
    calls = queue.payloads
    response = client.post("/devices/ingest", json={"object_key": f"devices/{DEVICE_ID}/reserved.jpg", "seq": 3})
    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    item, = [entry for entry in session.added if isinstance(entry, SourceItem)]
    assert item.user_id == OWNER
    assert item.device_id == DEVICE_ID
    assert item.device_seq == 3
    assert calls[0]["user_id"] == str(OWNER)


@pytest.mark.parametrize("same_key,expected", [(True, 200), (False, 404)])
def test_device_sequence_retry_requires_the_same_object(monkeypatch, same_key, expected):
    key = f"devices/{DEVICE_ID}/original.jpg"
    item = SimpleNamespace(id=uuid4(), storage_key=key)
    session = FakeSession(results=[FakeResult(scalar=item)])
    response = device_client(session, monkeypatch).post("/devices/ingest", json={
        "object_key": key if same_key else f"devices/{DEVICE_ID}/other.jpg", "seq": 3,
    })
    assert response.status_code == expected
    if same_key:
        assert response.json()["status"] == "duplicate"
    assert not session.added
    assert not session.committed


def test_device_retry_with_fresh_reserved_key_keeps_existing_source(monkeypatch):
    original_key = f"devices/{DEVICE_ID}/original.jpg"
    item = SimpleNamespace(id=uuid4(), storage_key=original_key)
    session = FakeSession(results=[FakeResult(scalar=item), FakeResult(scalar=SimpleNamespace())])
    response = device_client(session, monkeypatch).post("/devices/ingest", json={
        "object_key": f"devices/{DEVICE_ID}/fresh-reserved.jpg", "seq": 3,
    })
    assert response.status_code == 200
    assert response.json()["status"] == "duplicate"
    assert response.json()["item_id"] == str(item.id)
    assert item.storage_key == original_key
    assert not session.added
    assert session.committed
