"""Lightweight helpers for interacting with Qdrant."""

from __future__ import annotations

import hashlib
import random
from datetime import datetime
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional
from uuid import UUID

from google import genai
from loguru import logger
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

import httpx

from .access import vector_owner_filter
from .embedding_profiles import EmbeddingProfile, active_profile, profile_collections
from .config import get_settings
from .ai.usage import log_usage_counts, log_usage_from_response


@lru_cache(maxsize=1)
def get_qdrant_client() -> QdrantClient:
    settings = get_settings()
    return QdrantClient(url=str(settings.qdrant_url))

def _extract_collection_size(info: Any) -> Optional[int]:
    config = getattr(info, "config", None)
    params = getattr(config, "params", None) if config else None
    vectors = getattr(params, "vectors", None) if params else None
    if isinstance(vectors, qmodels.VectorParams):
        return vectors.size
    if isinstance(vectors, dict):
        if "size" in vectors:
            return vectors.get("size")
        first = next(iter(vectors.values()), None)
        if isinstance(first, dict):
            return first.get("size")
        if isinstance(first, qmodels.VectorParams):
            return first.size
    return None


def _collection(profile: EmbeddingProfile | None = None) -> str:
    settings = get_settings()
    return (profile or active_profile(settings)).collection(settings.qdrant_collection)


def ensure_collection(vector_size: int, collection: str | None = None) -> None:
    client = get_qdrant_client()
    collection = collection or _collection()
    if not client.collection_exists(collection):
        logger.info("Creating Qdrant collection {} (dim={})", collection, vector_size)
        client.create_collection(
            collection_name=collection,
            vectors_config=qmodels.VectorParams(size=vector_size, distance=qmodels.Distance.COSINE),
        )
        return
    try:
        info = client.get_collection(collection)
    except Exception:
        return
    existing_size = _extract_collection_size(info)
    if existing_size and existing_size != vector_size:
        raise RuntimeError(
            f"Qdrant collection {collection} size mismatch (expected {vector_size}, found {existing_size})."
        )


def _deterministic_vector(seed: int, size: int) -> List[float]:
    rng = random.Random(seed)
    return [rng.random() for _ in range(size)]


@lru_cache(maxsize=1)
def _get_genai_client() -> genai.Client:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is required for embedding requests.")
    return genai.Client(api_key=settings.gemini_api_key)


def _extract_embedding_values(embedding: Any) -> List[float]:
    if isinstance(embedding, dict):
        for key in ("values", "embedding", "vector", "data"):
            value = embedding.get(key)
            if isinstance(value, list):
                return value
    values = getattr(embedding, "values", None)
    if isinstance(values, list):
        return values
    values = getattr(embedding, "embedding", None)
    if isinstance(values, list):
        return values
    raise ValueError("Unable to parse embedding values from response")


def _extract_embeddings(response: Any) -> List[List[float]]:
    embeddings = getattr(response, "embeddings", None)
    if embeddings is None:
        embeddings = getattr(response, "embedding", None)
    if embeddings is None:
        return []
    if isinstance(embeddings, list):
        return [_extract_embedding_values(embed) for embed in embeddings]
    return [_extract_embedding_values(embeddings)]


def _deterministic_text_vector(text: str, size: int) -> List[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    seed = int.from_bytes(digest[:8], "big", signed=False)
    return _deterministic_vector(seed, size)


def _openai_http_client() -> httpx.Client:
    return httpx.Client(timeout=60)


def _openai_embed(texts: List[str], profile: EmbeddingProfile, *, user_id, item_id, step_name) -> List[List[float]]:
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is required for OpenAI embeddings")
    vectors: List[List[float]] = []
    with _openai_http_client() as client:
        for start in range(0, len(texts), settings.embedding_batch_size):
            batch = texts[start : start + settings.embedding_batch_size]
            body: Dict[str, Any] = {"model": profile.model, "input": batch}
            if profile.model.startswith("text-embedding-3"):
                body["dimensions"] = profile.dimension
            response = client.post(
                f"{settings.openai_base_url.rstrip('/')}/embeddings", json=body,
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            )
            response.raise_for_status()
            payload = response.json()
            # Embedding spend counts toward the owner's monthly AI budget like any other step.
            prompt_tokens = (payload.get("usage") or {}).get("prompt_tokens")
            if isinstance(prompt_tokens, int):
                log_usage_counts(user_id=user_id, item_id=item_id, provider="openai", model=profile.model,
                                 step_name=step_name, prompt_tokens=prompt_tokens)
            data = sorted(payload["data"], key=lambda entry: entry["index"])
            if len(data) != len(batch):
                raise RuntimeError("Embedding response length mismatch.")
            vectors.extend(entry["embedding"] for entry in data)
    return vectors


def embed_texts(
    texts: List[str],
    *,
    user_id: UUID | str | None = None,
    item_id: UUID | str | None = None,
    step_name: str = "embeddings",
    profile: EmbeddingProfile | None = None,
) -> List[List[float]]:
    settings = get_settings()
    profile = profile or active_profile(settings)
    if profile.provider == "none":
        return [_deterministic_text_vector(text, profile.dimension) for text in texts]
    if profile.provider == "openai":
        return _openai_embed(texts, profile, user_id=user_id, item_id=item_id, step_name=step_name)

    client = _get_genai_client()
    vectors: List[List[float]] = []
    batch_size = settings.embedding_batch_size
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        response = client.models.embed_content(
            model=profile.model,
            contents=batch,
        )
        log_usage_from_response(
            response,
            user_id=user_id,
            item_id=item_id,
            provider="gemini",
            model=profile.model,
            step_name=step_name,
        )
        embeddings = _extract_embeddings(response)
        if len(embeddings) != len(batch):
            raise RuntimeError("Embedding response length mismatch.")
        vectors.extend(embeddings)
    return vectors


def embed_text(
    text: str,
    *,
    user_id: UUID | str | None = None,
    item_id: UUID | str | None = None,
    step_name: str = "embeddings",
) -> List[float]:
    return embed_texts([text], user_id=user_id, item_id=item_id, step_name=step_name)[0]


def upsert_context_embeddings(contexts: Iterable[Any], profile: EmbeddingProfile | None = None) -> None:
    """Insert embeddings for processed contexts into the profile's collection."""

    settings = get_settings()
    client = get_qdrant_client()
    points: list[qmodels.PointStruct] = []
    vector_texts: list[str] = []
    context_list = list(contexts)
    for context in context_list:
        vector_texts.append(getattr(context, "vector_text", "") or "")
    if not vector_texts:
        return
    unique_user_ids = {getattr(context, "user_id", None) for context in context_list}
    resolved_user = next(iter(unique_user_ids)) if len(unique_user_ids) == 1 else None
    unique_source_ids = set()
    for context in context_list:
        source_ids = getattr(context, "source_item_ids", None)
        if isinstance(source_ids, list):
            unique_source_ids.update(source_ids)
    resolved_item = next(iter(unique_source_ids)) if len(unique_source_ids) == 1 else None
    profile = profile or active_profile(settings)
    collection = profile.collection(settings.qdrant_collection)
    vectors = embed_texts(
        vector_texts,
        user_id=resolved_user,
        item_id=resolved_item,
        step_name="embeddings",
        profile=profile,
    )
    vector_size = len(vectors[0]) if vectors else profile.dimension
    ensure_collection(vector_size, collection)
    if settings.embedding_provider == "gemini" and settings.embedding_dimension != vector_size:
        logger.warning(
            "Embedding dimension mismatch (config={} actual={}); update settings.embedding_dimension.",
            settings.embedding_dimension,
            vector_size,
        )
    for context, vector in zip(context_list, vectors):
        payload = {
            "context_id": str(context.id),
            "user_id": str(context.user_id),
            "context_type": getattr(context, "context_type", None),
            "is_episode": bool(getattr(context, "is_episode", False)),
            "title": getattr(context, "title", None),
            "summary": getattr(context, "summary", None),
            "keywords": getattr(context, "keywords", []),
            "event_time_utc": getattr(context, "event_time_utc", None).isoformat()
            if getattr(context, "event_time_utc", None)
            else None,
            "event_time_unix": getattr(context, "event_time_utc", None).timestamp()
            if getattr(context, "event_time_utc", None)
            else None,
            "source_item_ids": [str(value) for value in getattr(context, "source_item_ids", [])],
            "entities": getattr(context, "entities", []),
        }
        points.append(
            qmodels.PointStruct(id=str(context.id), vector=vector, payload=payload)
        )
    if not points:
        return
    logger.info("Upserting {} context embeddings", len(points))
    client.upsert(
        collection_name=collection,
        points=points,
        wait=True,
    )


def _build_filter(
    user_id: Optional[str],
    *,
    shared_context_ids: Iterable[str] = (),
    is_episode: Optional[bool] = None,
    context_type: Optional[str] = None,
    start_time: Optional[datetime | str] = None,
    end_time: Optional[datetime | str] = None,
) -> Optional[qmodels.Filter]:
    def _to_iso(value: datetime | str) -> Optional[str]:
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, str):
            return value
        return None

    def _to_timestamp(value: datetime | str) -> Optional[float]:
        if isinstance(value, datetime):
            return value.timestamp()
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return None
        return None

    owner = vector_owner_filter(user_id)
    owner_condition = qmodels.FieldCondition(key="user_id", match=qmodels.MatchValue(value=owner))
    shared = [str(value) for value in shared_context_ids]
    # The tenant scope is always a mandatory clause: own points, or points the
    # database says are shared with this viewer. It can never be omitted.
    scope: Any = (
        qmodels.Filter(should=[owner_condition, qmodels.HasIdCondition(has_id=shared)])
        if shared else owner_condition
    )
    must: list[Any] = [scope]
    if is_episode is not None:
        must.append(qmodels.FieldCondition(key="is_episode", match=qmodels.MatchValue(value=is_episode)))
    if context_type:
        must.append(qmodels.FieldCondition(key="context_type", match=qmodels.MatchValue(value=context_type)))
    if start_time or end_time:
        range_kwargs: dict[str, Any] = {}
        if start_time:
            iso_value = _to_iso(start_time)
            if iso_value:
                range_kwargs["gte"] = iso_value
        if end_time:
            iso_value = _to_iso(end_time)
            if iso_value:
                range_kwargs["lt"] = iso_value

        ts_kwargs: dict[str, Any] = {}
        if start_time:
            ts_value = _to_timestamp(start_time)
            if ts_value is not None:
                ts_kwargs["gte"] = ts_value
        if end_time:
            ts_value = _to_timestamp(end_time)
            if ts_value is not None:
                ts_kwargs["lt"] = ts_value

        if ts_kwargs:
            must.append(qmodels.FieldCondition(key="event_time_unix", range=qmodels.Range(**ts_kwargs)))
        else:
            datetime_range_cls = getattr(qmodels, "DatetimeRange", None) or getattr(qmodels, "DateTimeRange", None)
            if datetime_range_cls and range_kwargs:
                must.append(qmodels.FieldCondition(key="event_time_utc", range=datetime_range_cls(**range_kwargs)))
    return qmodels.Filter(must=must)


def search_contexts(
    query: str,
    limit: int = 5,
    user_id: Optional[str] = None,
    *,
    shared_context_ids: Iterable[str] = (),
    is_episode: Optional[bool] = None,
    context_type: Optional[str] = None,
    start_time: Optional[datetime | str] = None,
    end_time: Optional[datetime | str] = None,
) -> List[Dict[str, Any]]:
    """Query Qdrant using the configured embedding model."""

    settings = get_settings()
    client = get_qdrant_client()
    collection = _collection()
    vector = embed_text(query, user_id=user_id, step_name="search_embedding")
    ensure_collection(len(vector), collection)
    results = client.query_points(
        collection_name=collection,
        query=vector,
        limit=limit,
        with_payload=True,
        query_filter=_build_filter(
            user_id,
            shared_context_ids=shared_context_ids,
            is_episode=is_episode,
            context_type=context_type,
            start_time=start_time,
            end_time=end_time,
        ),
    )
    return [
        {
            "context_id": point.payload.get("context_id") or str(point.id),
            "score": point.score,
            "payload": point.payload,
        }
        for point in results.points
    ]


def delete_context_embeddings(context_ids: Iterable[str]) -> None:
    """Delete from every profile's collection so a rollback never resurrects them."""
    settings = get_settings()
    client = get_qdrant_client()
    ids = [str(context_id) for context_id in context_ids if context_id]
    if not ids:
        return
    for collection in profile_collections(client, settings.qdrant_collection):
        client.delete(
            collection_name=collection,
            points_selector=qmodels.PointIdsList(points=ids),
            wait=True,
        )


__all__ = [
    "get_qdrant_client",
    "ensure_collection",
    "embed_text",
    "upsert_context_embeddings",
    "search_contexts",
    "delete_context_embeddings",
]
