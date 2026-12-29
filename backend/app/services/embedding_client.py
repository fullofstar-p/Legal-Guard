"""
Real Semantic Embedding Engine supporting:
  1. OLLAMA (Highest Data Security — 100% offline intranet, e.g. `ollama pull bge-m3`)
  2. OPENAI_COMPAT (External free/commercial API, e.g. SiliconFlow free `BAAI/bge-m3` or DashScope `text-embedding-v3`)
  3. LOCAL_HASH (Zero-dependency fallback when neither Ollama nor Embedding API is configured)
"""
from dataclasses import dataclass
import time
from typing import List, Optional, Tuple
import httpx
from sqlalchemy.orm import Session

from app.models import SystemSetting
from app.services.retriever import compute_local_embedding


@dataclass
class EmbeddingRuntimeConfig:
    provider: str  # LOCAL_HASH | OLLAMA | OPENAI_COMPAT
    base_url: str
    api_key: str
    model: str


def load_embedding_config(db: Optional[Session]) -> EmbeddingRuntimeConfig:
    if db is None:
        return EmbeddingRuntimeConfig(
            provider="LOCAL_HASH",
            base_url="http://127.0.0.1:11434",
            api_key="",
            model="bge-m3",
        )
    rows = {r.key: r.value for r in db.query(SystemSetting).all()}
    provider = rows.get("embedding_provider", "LOCAL_HASH").strip().upper()
    if provider not in {"LOCAL_HASH", "OLLAMA", "OPENAI_COMPAT"}:
        provider = "LOCAL_HASH"
    return EmbeddingRuntimeConfig(
        provider=provider,
        base_url=rows.get("embedding_base_url", "http://127.0.0.1:11434").strip().rstrip("/"),
        api_key=rows.get("embedding_api_key", "").strip(),
        model=rows.get("embedding_model", "bge-m3").strip() or "bge-m3",
    )


def embed_texts(
    texts: List[str],
    cfg: EmbeddingRuntimeConfig,
) -> List[List[float]]:
    """
    Computes dense semantic vectors for a batch of texts using the active embedding provider.
    Falls back gracefully to local hashing if a remote/Ollama server is temporarily unreachable.
    """
    if not texts:
        return []

    if cfg.provider == "OLLAMA":
        try:
            url = f"{cfg.base_url}/api/embed"
            with httpx.Client(timeout=45) as client:
                resp = client.post(url, json={"model": cfg.model, "input": texts})
                resp.raise_for_status()
                data = resp.json()
                embs = data.get("embeddings")
                if isinstance(embs, list) and len(embs) == len(texts):
                    return [[round(float(x), 6) for x in v] for v in embs]
        except Exception:
            pass

    if cfg.provider == "OPENAI_COMPAT" and cfg.api_key:
        try:
            url = f"{cfg.base_url}/embeddings"
            out_vecs: List[List[float]] = []
            # Batch 16 texts per API call to respect provider batch limits
            with httpx.Client(timeout=45) as client:
                for i in range(0, len(texts), 16):
                    batch = [t[:2000] for t in texts[i : i + 16]]
                    resp = client.post(
                        url,
                        headers={
                            "Authorization": f"Bearer {cfg.api_key}",
                            "Content-Type": "application/json",
                        },
                        json={"model": cfg.model, "input": batch},
                    )
                    resp.raise_for_status()
                    items = resp.json().get("data", [])
                    items.sort(key=lambda x: x.get("index", 0))
                    for item in items:
                        out_vecs.append([round(float(x), 6) for x in item.get("embedding", [])])
            if len(out_vecs) == len(texts):
                return out_vecs
        except Exception:
            pass

    return [compute_local_embedding(t) for t in texts]


def embed_single(text: str, db: Optional[Session] = None, cfg: Optional[EmbeddingRuntimeConfig] = None) -> List[float]:
    runtime_cfg = cfg or load_embedding_config(db)
    vecs = embed_texts([text], runtime_cfg)
    return vecs[0] if vecs else compute_local_embedding(text)


def test_embedding_connection(cfg: EmbeddingRuntimeConfig) -> dict:
    if cfg.provider == "LOCAL_HASH":
        return {
            "ok": True,
            "provider": "LOCAL_HASH",
            "model": "local-bigram-hash-128d",
            "dim": 128,
            "latency_ms": 1,
            "error": "",
            "hint": "当前为内置轻量字词哈希兜底模式；建议启用本地 Ollama bge-m3（纯离线高安全）或硅基流动免费 BAAI/bge-m3 以获得真正语义检索精度。",
        }

    t0 = time.perf_counter()
    try:
        if cfg.provider == "OLLAMA":
            url = f"{cfg.base_url}/api/embed"
            with httpx.Client(timeout=15) as client:
                resp = client.post(url, json={"model": cfg.model, "input": ["测试合规向量化连通性"]})
                latency_ms = int((time.perf_counter() - t0) * 1000)
                if resp.status_code >= 400:
                    return {
                        "ok": False,
                        "provider": cfg.provider,
                        "model": cfg.model,
                        "dim": 0,
                        "latency_ms": latency_ms,
                        "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
                    }
                embs = resp.json().get("embeddings", [])
                dim = len(embs[0]) if embs else 0
                return {
                    "ok": dim > 0,
                    "provider": cfg.provider,
                    "model": cfg.model,
                    "dim": dim,
                    "latency_ms": latency_ms,
                    "error": "" if dim > 0 else "未返回有效向量数组",
                }
        else:
            if not cfg.api_key:
                return {
                    "ok": False,
                    "provider": cfg.provider,
                    "model": cfg.model,
                    "dim": 0,
                    "latency_ms": 0,
                    "error": "请填写 Embedding API Key",
                }
            url = f"{cfg.base_url}/embeddings"
            with httpx.Client(timeout=15) as client:
                resp = client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {cfg.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"model": cfg.model, "input": ["测试合规向量化连通性"]},
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                if resp.status_code >= 400:
                    return {
                        "ok": False,
                        "provider": cfg.provider,
                        "model": cfg.model,
                        "dim": 0,
                        "latency_ms": latency_ms,
                        "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
                    }
                items = resp.json().get("data", [])
                dim = len(items[0].get("embedding", [])) if items else 0
                return {
                    "ok": dim > 0,
                    "provider": cfg.provider,
                    "model": cfg.model,
                    "dim": dim,
                    "latency_ms": latency_ms,
                    "error": "" if dim > 0 else "未返回有效向量数组",
                }
    except Exception as exc:
        return {
            "ok": False,
            "provider": cfg.provider,
            "model": cfg.model,
            "dim": 0,
            "latency_ms": int((time.perf_counter() - t0) * 1000),
            "error": str(exc)[:220],
        }
