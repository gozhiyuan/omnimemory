"""Single access policy: declared route capabilities and shared-memory filters."""

import pathlib
from types import SimpleNamespace
import re
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from starlette.requests import Request

from app import access, auth
from app.db.models import ProcessedContext, SourceItem
from app.main import app
from app.vectorstore import _build_filter

READ_METHODS = {"GET", "HEAD", "OPTIONS"}
APP_DIR = pathlib.Path(__file__).resolve().parents[1] / "app"


def _depends_on_user_auth(dependant) -> bool:
    for dependency in dependant.dependencies:
        if dependency.call in (auth.get_current_user, auth.get_current_user_id):
            return True
        if _depends_on_user_auth(dependency):
            return True
    return False


def _user_mutation_routes():
    for template, route in auth.iter_api_routes(app.routes):
        if _depends_on_user_auth(route.dependant):
            for method in route.methods - READ_METHODS:
                yield method, template


def key_user(*scopes):
    return auth.AuthUser(
        id=uuid4(), subject="api_key:test", credential_type="api_key",
        claims={"api_key_id": "test", "scopes": list(scopes)},
    )


def routed_request(method: str, template: str, concrete: str) -> Request:
    route = next(r for t, r in auth.iter_api_routes(app.routes) if t == template)
    return Request({"type": "http", "method": method, "path": concrete, "headers": [], "route": route, "app": app})


def test_every_user_mutation_route_declares_its_capability():
    undeclared = sorted(
        f"{method} {path}" for method, path in _user_mutation_routes()
        if (method, path) not in auth.ROUTE_CAPABILITIES
    )
    assert undeclared == [], "Declare a capability in auth.ROUTE_CAPABILITIES"


def test_declared_routes_exist():
    actual = set(_user_mutation_routes())
    stale = sorted(f"{m} {p}" for m, p in auth.ROUTE_CAPABILITIES if (m, p) not in actual)
    assert stale == []


def test_prompt_deletion_is_settings_not_memory_deletion():
    request = routed_request("DELETE", "/api/openclaw/prompts/{name}", "/api/openclaw/prompts/daily")
    with pytest.raises(HTTPException) as exc:
        auth.enforce_request_scope(request, key_user("memory:delete"))
    assert exc.value.status_code == 403
    assert "interactive session" in exc.value.detail


def test_openclaw_search_is_a_read():
    request = routed_request("POST", "/api/openclaw/search", "/api/openclaw/search")
    auth.enforce_request_scope(request, key_user("memory:read"))


def test_summary_reset_requires_reprocess_capability():
    request = routed_request(
        "POST", "/timeline/daily-summaries/{context_id}/reset", "/timeline/daily-summaries/abc/reset"
    )
    with pytest.raises(HTTPException):
        auth.enforce_request_scope(request, key_user("memory:correct"))
    auth.enforce_request_scope(request, key_user("memory:reprocess"))


def test_unmatched_mutation_falls_back_to_broad_legacy_write():
    request = Request({"type": "http", "method": "POST", "path": "/not-declared", "headers": []})
    with pytest.raises(HTTPException):
        auth.enforce_request_scope(request, key_user("memory:write"))
    auth.enforce_request_scope(request, key_user("write"))


def test_vector_search_refuses_an_unscoped_query():
    with pytest.raises(ValueError):
        _build_filter(None)
    with pytest.raises(ValueError):
        _build_filter("None")


def test_readable_clause_filters_by_owner():
    user_id = uuid4()
    clause = access.readable(SourceItem, user_id)
    compiled = clause.compile(compile_kwargs={"literal_binds": True})
    assert "source_items.user_id" in str(compiled)
    assert user_id.hex in str(compiled).replace("-", "")


def test_writable_rejects_unshareable_models_by_name():
    with pytest.raises(TypeError):
        access.readable(object, uuid4())
    assert access.writable(ProcessedContext, uuid4()) is not None


SHARED_FILTER = re.compile(r"\b(SourceItem|ProcessedContext|DerivedArtifact|TextMemory)\.user_id\s*==")
# Background tasks, pipeline steps, and admin scripts act as the owner, not a viewer.
OWNER_ACTING = ("tasks/", "pipeline/", "scripts/", "access.py")


def test_viewer_paths_use_the_shared_access_policy():
    offenders = []
    for path in APP_DIR.rglob("*.py"):
        relative = path.relative_to(APP_DIR).as_posix()
        if relative.startswith(OWNER_ACTING):
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if SHARED_FILTER.search(line):
                offenders.append(f"{relative}:{number}")
    assert offenders == [], "Use access.readable()/writable() for shareable memory models"


def test_vector_filter_always_scopes_to_owner_or_shared_ids():
    owner = str(uuid4())
    shared = [str(uuid4())]
    for kwargs in ({}, {"shared_context_ids": shared}, {"shared_context_ids": shared, "is_episode": True}):
        built = _build_filter(owner, **kwargs)
        assert built is not None and built.must, kwargs
        scope = built.must[0]
        if kwargs.get("shared_context_ids"):
            assert scope.should[0].match.value == owner
            assert scope.should[1].has_id == shared
        else:
            assert scope.match.value == owner


def test_route_template_is_never_a_prefixless_fragment():
    """Newer FastAPI reports only the sub-router path in scope["route"]."""
    fragment = SimpleNamespace(path="/items/{item_id}")
    request = Request({"type": "http", "method": "DELETE", "path": "/timeline/items/abc", "headers": [],
                       "route": fragment, "app": app})
    assert auth.route_template(request) == "/timeline/items/{item_id}"
