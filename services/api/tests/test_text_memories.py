"""Validation and permission checks for bounded text capture."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.auth import AuthUser, get_current_user
from app.db.session import get_session
from app.routes import text_memories as routes
from app.routes.text_memories import (
    IngestTextMemoryRequest,
    TextMemoryCorrectionRequest,
    TextMemorySearchRequest,
)
from app.text_memories import request_fingerprint
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError


def test_capture_defaults_preserve_original_text_and_unknown_time():
    request = IngestTextMemoryRequest(
        idempotency_key="capture-1", content="  Today I felt sad.  "
    )
    assert request.content == "  Today I felt sad.  "
    assert request.visibility == "private"
    assert request.occurred_at is None
    assert request.time_precision == "unknown"
    assert request.content_form == "user_quote"
    assert request.author_kind == "user"


@pytest.mark.parametrize(
    "changes",
    [
        {"user_id": str(uuid4())},
        {"visibility": "family"},
        {"content": " "},
        {"content": "a" * 20_001},
        {"content_form": "assistant_generated"},
        {"author_kind": "assistant"},
        {"source_url": "javascript:alert(1)"},
        {"source_url": "https://user:secret@example.com/chat"},
        {"occurred_at": "2026-11-28T13:00:00", "time_precision": "minute"},
        {"occurred_at": "2026-11-28T13:00:00Z"},
        {"time_precision": "second"},
        {"occurred_timezone": "Made/Up"},
        {"idempotency_key": "../overwrite"},
        {"source_kind": "chat_export"},
    ],
)
def test_capture_rejects_forged_or_inconsistent_provenance(changes):
    payload = {
        "idempotency_key": "capture-1",
        "content": "My original words",
        **changes,
    }
    with pytest.raises(ValidationError):
        IngestTextMemoryRequest(**payload)


def test_assistant_excerpt_has_distinct_author_and_source():
    request = IngestTextMemoryRequest(
        idempotency_key="assistant-1",
        content="A generated summary",
        source_kind="chat_excerpt",
        content_form="assistant_generated",
        author_kind="assistant",
        source_app="ChatGPT",
        conversation_ref="example-session",
        source_url="https://example.com/conversation/1",
    )
    assert request.content_form == "assistant_generated"
    assert request.author_kind == "assistant"


def test_event_time_normalization_preserves_timezone_and_precision():
    request = IngestTextMemoryRequest(
        idempotency_key="capture-1",
        content="Met a friend",
        occurred_at="2026-11-28T13:00:00-08:00",
        occurred_timezone="America/Los_Angeles",
        time_precision="minute",
    )
    assert request.occurred_at == datetime(2026, 11, 28, 21, 0, tzinfo=UTC)
    assert request.occurred_timezone == "America/Los_Angeles"
    assert request.time_precision == "minute"


def test_fingerprint_covers_provenance_but_not_dict_order():
    first = {"content": "A memory", "author_kind": "user"}
    assert request_fingerprint(first) == request_fingerprint(
        dict(reversed(list(first.items())))
    )
    assert request_fingerprint(first) != request_fingerprint(
        {**first, "author_kind": "assistant"}
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"query": "x" * 1001},
        {"limit": 0},
        {"limit": 51},
        {"cursor": "x" * 513},
        {"occurred_after": "2026-11-28T12:00:00"},
        {
            "occurred_after": "2026-11-29T00:00:00Z",
            "occurred_before": "2026-11-28T00:00:00Z",
        },
    ],
)
def test_search_is_bounded_and_dates_are_explicit(payload):
    with pytest.raises(ValidationError):
        TextMemorySearchRequest(**payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"expected_revision": 0, "content": "changed"},
        {"expected_revision": 1, "content": " "},
        {"expected_revision": 1, "content": "changed", "user_id": str(uuid4())},
    ],
)
def test_corrections_are_bounded_and_cannot_change_owner(payload):
    with pytest.raises(ValidationError):
        TextMemoryCorrectionRequest(**payload)


@pytest.mark.parametrize(
    "cursor", ["invalid", "aA==", "bnVsbA==", "W10=", "WzEsMl0=", "ü"]
)
def test_invalid_pagination_cursor_returns_422(cursor):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        routes._decode_cursor(cursor)
    assert error.value.status_code == 422


@pytest.fixture
def client(monkeypatch):
    application = FastAPI()
    application.include_router(routes.router, prefix="/memory")
    application.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=uuid4(), subject="test-user"
    )
    application.dependency_overrides[get_session] = lambda: object()
    monkeypatch.setattr(
        routes,
        "get_settings",
        lambda: SimpleNamespace(
            text_capture_enabled=False, text_capture_max_chars=20_000
        ),
    )
    return TestClient(application)


def test_capture_disabled_prevents_database_operation(client):
    response = client.post(
        "/memory/ingest", json={"idempotency_key": "test", "content": "A memory"}
    )
    assert response.status_code == 403
    assert "disabled" in response.json()["detail"]


def test_read_only_api_key_cannot_capture(client, monkeypatch):
    monkeypatch.setattr(
        routes,
        "get_settings",
        lambda: SimpleNamespace(
            text_capture_enabled=True, text_capture_max_chars=20_000
        ),
    )
    key_id = uuid4()
    client.app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=uuid4(),
        subject=f"api_key:{key_id}",
        claims={"api_key_id": str(key_id), "scopes": ["read"]},
    )
    response = client.post(
        "/memory/ingest", json={"idempotency_key": "test", "content": "A memory"}
    )
    assert response.status_code == 403


def test_runtime_text_limit_applies_before_database(client, monkeypatch):
    monkeypatch.setattr(
        routes,
        "get_settings",
        lambda: SimpleNamespace(text_capture_enabled=True, text_capture_max_chars=5),
    )
    response = client.post(
        "/memory/ingest", json={"idempotency_key": "test", "content": "A longer memory"}
    )
    assert response.status_code == 413


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_capture_only_key_cannot_modify_existing_memory(client, monkeypatch, method):
    monkeypatch.setattr(routes, "get_settings", lambda: SimpleNamespace(text_capture_enabled=True, text_capture_max_chars=20_000))
    client.app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id=uuid4(), subject="capture-key", credential_type="api_key",
        claims={"scopes": ["memory:write"]},
    )
    memory_id = uuid4()
    if method == "PATCH":
        response = client.patch(f"/memory/items/{memory_id}", json={"expected_revision": 1, "content": "Changed"})
    else:
        response = client.delete(f"/memory/items/{memory_id}?expected_revision=1")
    assert response.status_code == 403
    assert "Missing required scope" in response.json()["detail"]


def test_owner_can_forget_text_even_when_capture_is_disabled(client, monkeypatch):
    """Turning capture off must never remove the owner's ability to delete."""
    memory_id = uuid4()
    deleted = {}

    async def fake_delete(session, user_id, target, *, expected_revision):
        deleted["id"] = target
        return SimpleNamespace(id=target, revision=expected_revision + 1)

    monkeypatch.setattr(routes, "delete_text", fake_delete)
    response = client.delete(f"/memory/items/{memory_id}?expected_revision=1")
    assert response.status_code == 200
    assert deleted["id"] == memory_id
    assert response.json()["status"] == "deleted"
