"""双路召回 + RRF 融合（DEC-08）。

契约：先在**可见集合**内各自排序，再融合；任何未授权 chunk 不进入候选。
环境静默失败一律显式记录：`embed_degraded` / `embed_cold`。
"""

import time

from src.authz import can_view
from src.embeddings import EmbedError, encode

RRF_K = 60


def ref_of(hit):
    return f"{hit['doc_id']}#{hit['chunk_id']}"


def visible_chunks(index, viewer):
    """索引里当前身份能看到的全部 chunk（带 doc_id/source/vector）。"""
    chunks = []
    for doc_id, doc in index["docs"].items():
        for chunk in doc["chunks"]:
            if not can_view({"team": chunk.get("team")}, viewer):
                continue
            chunks.append(
                {
                    "doc_id": doc_id,
                    "source": doc["source"],
                    "chunk_id": chunk["chunk_id"],
                    "line_start": chunk["line_start"],
                    "line_end": chunk["line_end"],
                    "text": chunk["text"],
                    "team": chunk.get("team"),
                    "owner": chunk.get("owner"),
                    "vector": chunk.get("vector"),
                }
            )
    chunks.sort(key=ref_of)
    return chunks


def lexical_ranking(index, question, viewer):
    """词法通道：沿用 R2/R3 的打分，权限过滤在这一层就完成。"""
    from src.ask import rank_hits

    return [hit for hit in rank_hits(index, question) if can_view({"team": hit["team"]}, viewer)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def ensure_vectors(chunks, embed=encode):
    """缺向量的 chunk 现场补齐；返回 (chunks, cold, degraded)。"""
    missing = [c for c in chunks if not c.get("vector")]
    if not missing:
        return chunks, False, False
    try:
        vectors = embed([c["text"] for c in missing])
    except EmbedError:
        return chunks, False, True
    for chunk, vector in zip(missing, vectors):
        chunk["vector"] = vector
    return chunks, True, False


def vector_ranking(chunks, query_vector):
    """向量通道：cos 相似度，只在传入的（已过滤）集合内比较。"""
    scored = [{**c, "score": _dot(c["vector"], query_vector)} for c in chunks if c.get("vector")]
    scored.sort(key=lambda h: (-h["score"], ref_of(h)))
    return scored


def _lexical_only(lexical, limit, meta):
    """向量不可用时的唯一出口：只用词法，meta 里留痕。"""
    meta["channels"]["vector_count"] = 0
    meta["fusion_mode"] = "lexical_only"
    merged = [
        {**hit, "rrf_score": hit["score"], "ranks": {"lexical": pos + 1}}
        for pos, hit in enumerate(lexical)
    ][:limit]
    return merged, meta


def fuse(lexical, vector, k=RRF_K, limit=None):
    """RRF：分数只由名次决定，两路量纲不必可比。"""
    scores, by_ref, ranks = {}, {}, {}
    for channel, hits in (("lexical", lexical), ("vector", vector)):
        for pos, hit in enumerate(hits):
            key = ref_of(hit)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + pos + 1)
            by_ref.setdefault(key, hit)
            ranks.setdefault(key, {})[channel] = pos + 1
    merged = []
    for key in sorted(scores, key=lambda key: (-scores[key], key)):
        merged.append({**by_ref[key], "rrf_score": scores[key], "ranks": ranks[key]})
    return merged[:limit] if limit else merged


def _vector_only(chunks, query_vector, limit, meta):
    """R6 重试分支②的换通道出口：只用向量通道（DEC-16）。"""
    meta["fusion_mode"] = "vector_only"
    ranked = vector_ranking(chunks, query_vector)
    merged = [
        {**hit, "rrf_score": hit["score"], "ranks": {"vector": pos + 1}}
        for pos, hit in enumerate(ranked)
    ]
    return merged[:limit], meta


def retrieve(index, question, viewer, limit=8, embed=encode, mode="rrf"):
    """返回 (融合后的候选, meta)。meta 用于 trace，不参与打分。

    mode="rrf" 词法+向量融合；mode="vector" 纯向量（R6 重试换通道用）。
    """
    meta = {
        "embed_degraded": False,
        "embed_cold": False,
        "fusion_mode": "rrf",
        "timings_ms": {},
        "channels": {},
    }

    started = time.time()
    from src.ask import rank_hits

    ranked = rank_hits(index, question)
    blocked = sum(1 for h in ranked if not can_view({"team": h["team"]}, viewer))
    lexical = [h for h in ranked if can_view({"team": h["team"]}, viewer)]
    meta["acl_blocked"] = blocked  # 有命中被权限拦下：R6 据此保留「无可见资料」语义
    meta["timings_ms"]["lexical"] = int((time.time() - started) * 1000)
    meta["channels"]["lexical_count"] = len(lexical)

    started = time.time()
    chunks, cold, degraded = ensure_vectors(visible_chunks(index, viewer), embed=embed)
    meta["embed_cold"] = cold
    meta["embed_degraded"] = degraded
    meta["timings_ms"]["embed"] = int((time.time() - started) * 1000)

    if degraded:
        return _lexical_only(lexical, limit, meta)

    started = time.time()
    try:
        query_vector = embed([question])[0]
    except EmbedError:
        meta["embed_degraded"] = True
        return _lexical_only(lexical, limit, meta)
    meta["timings_ms"]["encode"] = int((time.time() - started) * 1000)

    started = time.time()
    vector = vector_ranking(chunks, query_vector)
    meta["timings_ms"]["vector"] = int((time.time() - started) * 1000)
    meta["channels"]["vector_count"] = len(vector)

    if mode == "vector":
        return _vector_only(chunks, query_vector, limit, meta)
    meta["fusion_mode"] = "rrf"
    return fuse(lexical, vector, limit=limit), meta
