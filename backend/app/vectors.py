"""Embeddings (fastembed, local and free) and the Qdrant vector store."""
import hashlib
import math
import re
import uuid
from functools import lru_cache

from qdrant_client import QdrantClient, models

from .config import settings


class HashEmbedder:
    """Deterministic bag-of-words embedder for offline tests (no model download)."""
    dim = 256

    def embed(self, texts):
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for w in re.findall(r"[a-z0-9]+", t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1
            n = math.sqrt(sum(x * x for x in v)) or 1
            out.append([x / n for x in v])
        return out


class FastEmbedder:
    def __init__(self, model):
        import os
        from fastembed import TextEmbedding
        self.model = TextEmbedding(model, cache_dir=os.environ.get("FASTEMBED_CACHE_PATH"))
        self.dim = len(next(iter(self.model.embed(["probe"]))))

    def embed(self, texts):
        return [v.tolist() for v in self.model.embed(list(texts))]


@lru_cache
def embedder():
    return HashEmbedder() if settings.embed_backend == "hash" else FastEmbedder(settings.embed_model)


@lru_cache
def client():
    if settings.qdrant_url:
        return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key)
    return QdrantClient(location=":memory:") if settings.qdrant_path == ":memory:" else QdrantClient(path=settings.qdrant_path)


def ensure_collection():
    c = client()
    if not c.collection_exists(settings.collection):
        c.create_collection(settings.collection, vectors_config=models.VectorParams(size=embedder().dim, distance=models.Distance.COSINE))
        c.create_payload_index(settings.collection, "workspace_id", models.PayloadSchemaType.INTEGER)


def upsert(workspace_id: int, doc_id: int, chunks: list[dict]):
    """chunks: [{text, source, page}]"""
    vecs = embedder().embed([c["text"] for c in chunks])
    client().upsert(settings.collection, points=[
        models.PointStruct(id=str(uuid.uuid4()), vector=v, payload={**c, "workspace_id": workspace_id, "doc_id": doc_id})
        for c, v in zip(chunks, vecs)])


def _ws(workspace_id, doc_id=None):
    must = [models.FieldCondition(key="workspace_id", match=models.MatchValue(value=workspace_id))]
    if doc_id is not None:
        must.append(models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id)))
    return models.Filter(must=must)


def search(workspace_id: int, query: str, k: int | None = None, min_score: float = 0.0) -> list[dict]:
    vec = embedder().embed([query])[0]
    hits = client().query_points(settings.collection, query=vec, query_filter=_ws(workspace_id), limit=k or settings.retrieve_k).points
    return [{**h.payload, "score": round(h.score, 3)} for h in hits if h.score >= min_score]


def delete_doc(workspace_id: int, doc_id: int):
    client().delete(settings.collection, points_selector=models.FilterSelector(filter=_ws(workspace_id, doc_id)))
