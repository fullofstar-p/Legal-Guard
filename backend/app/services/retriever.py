import hashlib
import math
import re
from collections import Counter
from typing import Dict, List, Sequence, Tuple


_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def tokenize_zh(text: str) -> List[str]:
    """
    Lightweight pure-Python Chinese + English tokenizer using unigrams + Chinese bigrams.
    Zero external C dependencies and fast on pure CPU.
    """
    raw_tokens = _TOKEN_RE.findall((text or "").lower())
    out: List[str] = []
    zh_run: List[str] = []

    def _flush_zh():
        if not zh_run:
            return
        # Add single chars and bigrams for strong Chinese phrase recall
        out.extend(zh_run)
        for i in range(len(zh_run) - 1):
            out.append(zh_run[i] + zh_run[i + 1])
        zh_run.clear()

    for tok in raw_tokens:
        if len(tok) == 1 and "\u4e00" <= tok <= "\u9fff":
            zh_run.append(tok)
        else:
            _flush_zh()
            out.append(tok)
    _flush_zh()
    return out


def compute_local_embedding(text: str, dim: int = 128) -> List[float]:
    """
    Deterministic lightweight local feature-hashed dense vector (pure CPU, zero external API).
    In Docker production with fastembed ONNX enabled, this can be swapped transparently for BGE-small-zh.
    """
    vec = [0.0] * dim
    tokens = tokenize_zh(text)
    if not tokens:
        return vec
    counts = Counter(tokens)
    for tok, cnt in counts.items():
        h = hashlib.md5(tok.encode("utf-8")).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        # Weight bigrams and multi-char tokens higher than single chars
        weight = (1.5 if len(tok) >= 2 else 0.7) * (1.0 + math.log(cnt))
        vec[idx] += sign * weight
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 5) for v in vec]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, (dot / (na * nb) + 1.0) / 2.0))


def bm25_scores(query: str, documents: List[str], k1: float = 1.5, b: float = 0.75) -> List[float]:
    if not documents:
        return []
    q_tokens = tokenize_zh(query)
    if not q_tokens:
        return [0.0] * len(documents)

    doc_tokens_list = [tokenize_zh(d) for d in documents]
    n_docs = len(doc_tokens_list)
    avgdl = sum(len(t) for t in doc_tokens_list) / max(n_docs, 1)

    df: Dict[str, int] = {}
    for dt in doc_tokens_list:
        for term in set(dt):
            df[term] = df.get(term, 0) + 1

    scores: List[float] = []
    for dt in doc_tokens_list:
        tf = Counter(dt)
        dl = len(dt) or 1
        s = 0.0
        for qt in set(q_tokens):
            freq = tf.get(qt, 0)
            if freq == 0:
                continue
            n_q = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - n_q + 0.5) / (n_q + 0.5))
            denom = freq + k1 * (1.0 - b + b * dl / max(avgdl, 1.0))
            s += idf * (freq * (k1 + 1.0) / denom)
        scores.append(s)

    max_s = max(scores) if scores else 0.0
    if max_s > 0:
        scores = [s / max_s for s in scores]
    return scores


def hybrid_rank(
    query: str,
    documents: List[str],
    doc_embeddings: List[List[float]] | None = None,
    query_embedding: List[float] | None = None,
    keywords: List[str] | None = None,
    top_k: int = 4,
) -> List[Tuple[int, float]]:
    """
    Hybrid retrieval combining BM25 lexical matching + dense vector cosine similarity + exact keyword boost.
    Supports both real semantic embeddings (Ollama bge-m3 / external API, e.g. 1024-dim) and local hash fallback.
    """
    if not documents:
        return []
    lex = bm25_scores(query, documents)
    q_emb = query_embedding if query_embedding else compute_local_embedding(query)
    if doc_embeddings is None:
        doc_embeddings = [compute_local_embedding(d) for d in documents]

    # When using real high-dim semantic embeddings (>=256d), weight semantic similarity higher!
    is_real_semantic = len(q_emb) >= 256
    w_vec = 0.58 if is_real_semantic else 0.33
    w_lex = 0.32 if is_real_semantic else 0.52

    results: List[Tuple[int, float]] = []
    kw_list = [k.strip().lower() for k in (keywords or []) if k.strip()]

    for i, doc in enumerate(documents):
        d_emb = doc_embeddings[i] if i < len(doc_embeddings) else []
        vec_sim = cosine_similarity(q_emb, d_emb) if (d_emb and len(d_emb) == len(q_emb)) else 0.0
        doc_lower = doc.lower()
        kw_hits = sum(1 for kw in kw_list if kw in doc_lower)
        kw_boost = min(0.30, kw_hits * 0.12) if kw_list else 0.0
        score = w_lex * lex[i] + w_vec * vec_sim + kw_boost
        results.append((i, round(min(1.0, score), 4)))

    results.sort(key=lambda x: x[1], reverse=True)
    return results[:top_k]
