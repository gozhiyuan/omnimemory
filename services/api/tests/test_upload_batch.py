"""Tests for the batch upload ingest endpoint."""

from types import SimpleNamespace
from uuid import UUID

import pytest
from app.auth import AuthUser, get_current_user
from app.config import get_settings
from app.db.session import get_session
from app.main import app
from app.routes import upload as upload_module
from fastapi.testclient import TestClient

from tests.helpers import FakeResult, FakeSession, override_get_session

USER_ID = UUID("12345678-1234-5678-1234-567812345678")


@pytest.fixture(autouse=True)
def upload_identity():
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=USER_ID, subject="test")


def test_batch_ingest_queues_items(monkeypatch):
    fake_session = FakeSession(results=[FakeResult(scalar=True), FakeResult(scalar=True)])
    tasks = []

    def fake_delay(payload):
        tasks.append(payload)
        return SimpleNamespace(id=f"task-{payload['item_id']}")

    app.dependency_overrides[get_session] = override_get_session(fake_session)
    monkeypatch.setattr(upload_module.process_item, "delay", fake_delay)

    client = TestClient(app)
    response = client.post(
        "/upload/ingest/batch",
        json={
            "items": [
                {
                    "storage_key": f"users/{USER_ID}/uploads/ui/2025/03/01/test-a.jpg",
                    "item_type": "photo",
                    "content_type": "image/jpeg",
                    "original_filename": "test-a.jpg",
                    "size_bytes": 1234,
                },
                {
                    "storage_key": f"users/{USER_ID}/uploads/ui/2025/03/01/test-b.jpg",
                    "item_type": "photo",
                    "content_type": "image/jpeg",
                    "original_filename": "test-b.jpg",
                    "size_bytes": 2345,
                },
            ]
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["accepted"] == 2
    assert payload["failed"] == 0
    assert len(payload["results"]) == 2
    assert all(result["status"] == "queued" for result in payload["results"])
    assert len(tasks) == 2


def test_batch_ingest_rejects_invalid_items(monkeypatch):
    fake_session = FakeSession()
    tasks = []

    def fake_delay(payload):
        tasks.append(payload)
        return SimpleNamespace(id=f"task-{payload['item_id']}")

    settings = get_settings()

    app.dependency_overrides[get_session] = override_get_session(fake_session)
    monkeypatch.setattr(upload_module.process_item, "delay", fake_delay)

    client = TestClient(app)
    response = client.post(
        "/upload/ingest/batch",
        json={
            "items": [
                {
                    "storage_key": "uploads/ui/2025/03/01/too-big.jpg",
                    "item_type": "photo",
                    "content_type": "image/jpeg",
                    "original_filename": "too-big.jpg",
                    "size_bytes": settings.media_max_bytes + 1,
                }
            ]
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["accepted"] == 0
    assert payload["failed"] == 1
    assert payload["results"][0]["status"] == "rejected"
    assert "max size" in payload["results"][0]["error"]
    assert tasks == []


def test_batch_ingest_rejects_foreign_references_without_queueing_them(monkeypatch):
    session = FakeSession(results=[FakeResult(scalar=True), FakeResult(scalar=None)])
    tasks = []
    monkeypatch.setattr(upload_module.process_item, "delay", lambda payload: (
        tasks.append(payload) or SimpleNamespace(id=f"task-{payload['item_id']}")
    ))
    app.dependency_overrides[get_session] = override_get_session(session)
    response = TestClient(app).post("/upload/ingest/batch", json={"items": [
        {"storage_key": f"users/{USER_ID}/uploads/owned.jpg", "item_type": "photo"},
        {"storage_key": "users/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/uploads/other.jpg", "item_type": "photo"},
        {"storage_key": f"users/{USER_ID}/uploads/forged.jpg", "item_type": "photo",
         "user_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"},
        {"storage_key": "http://127.0.0.1/private", "item_type": "photo"},
    ]})
    assert response.status_code == 200
    payload = response.json()
    assert (payload["accepted"], payload["failed"]) == (1, 3)
    assert [entry["status"] for entry in payload["results"]] == ["queued", "rejected", "rejected", "rejected"]
    assert len(tasks) == 1
    assert tasks[0]["user_id"] == str(USER_ID)
