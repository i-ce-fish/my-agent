"""一次性实验：词法 / 向量 / RRF / 加权 四种排序在标注题集上的 Recall@3。

不改 src/，只复用 rank_hits 与权限过滤。用法：python3 -m experiments.vector_probe
"""

import json
from pathlib import Path

from src.ask import rank_hits
from src.authz import load_acl, load_users, can_view, viewer_of

ROOT = Path(__file__).resolve().parents[1]

EASY = [
    ("部署后 502 怎么排查", "502"),
    ("502", "502"),
    ("网关返回非法响应怎么排查", "502"),
    ("灰度发布放多少流量", "runbook"),
    ("上线前要检查哪些东西", "runbook"),
    ("回滚什么时候该做", "runbook"),
    ("例行维护窗口是几点", "notice"),
    ("停了多久算正常维护", "notice"),
    ("文档权限按什么分", "permissions"),
    ("谁能改权限", "permissions"),
]
HARD = [
    ("服务器那边出错了但机器没死", "502"),
    ("怎么知道该不该退版本", "runbook"),
    ("新功能先给一小部分人用的节奏", "runbook"),
    ("半夜会不会停服务", "notice"),
    ("改谁能看哪些文件要走什么流程", "permissions"),
    ("收到异常响应时按什么顺序看", "502"),
    ("上线前要准备哪些东西", "runbook"),
]


def lexical_ranking(model, index, viewer, q):
    ranked = rank_hits(index, q)
    return [h for h in ranked if can_view({"team": h["team"]}, viewer)]


def vector_ranking(model, chunks, viewer, q):
    import numpy as np

    texts = [c["text"] for c in chunks]
    vecs = model.encode(texts, normalize_embeddings=True)
    qv = model.encode([q], normalize_embeddings=True)[0]
    sims = vecs @ qv
    order = sims.argsort()[::-1]
    return [{**chunks[i], "score": float(sims[i])} for i in order]


def rrf(rank_a, rank_b, k=60):
    score, docs = {}, {}
    for ranks in (rank_a, rank_b):
        for pos, hit in enumerate(ranks):
            key = (hit["doc_id"], hit["chunk_id"])
            score[key] = score.get(key, 0) + 1.0 / (k + pos + 1)
            docs[key] = hit
    order = sorted(score, key=lambda key: -score[key])
    return [docs[key] for key in order]


def weighted(rank_a, rank_b, wa=0.5):
    def norm(ranks):
        if not ranks:
            return []
        vals = [h["score"] for h in ranks]
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1.0
        return [{**h, "score": (h["score"] - lo) / span} for h in ranks]

    merged = {}
    for ranks, w in ((norm(rank_a), wa), (norm(rank_b), 1 - wa)):
        for hit in ranks:
            key = (hit["doc_id"], hit["chunk_id"])
            merged[key] = merged.get(key, {**hit, "score": 0.0})
            merged[key]["score"] += w * hit["score"]
    order = sorted(merged, key=lambda key: -merged[key]["score"])
    return [merged[key] for key in order]


def evaluate(name, cases, ranker):
    hit3 = top1 = 0
    misses = []
    for q, want in cases:
        docs = [h["doc_id"] for h in ranker(q)[:3]]
        if docs and docs[0] == want:
            top1 += 1
        if want in docs:
            hit3 += 1
        else:
            misses.append(q)
    return {"name": name, "recall3": hit3, "top1": top1, "n": len(cases), "misses": misses}


def main():
    from sentence_transformers import SentenceTransformer

    index = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))
    users = load_users(ROOT / "docs/fixtures/users.json")
    load_acl(ROOT / "docs/fixtures/acl.json")
    viewer = viewer_of(users, "dave")

    chunks = []
    for doc_id, doc in index["docs"].items():
        for chunk in doc["chunks"]:
            if can_view({"team": chunk.get("team")}, viewer):
                chunks.append({**chunk, "doc_id": doc_id, "source": doc["source"]})

    model = SentenceTransformer("BAAI/bge-small-zh-v1.5", device="cpu")
    methods = {
        "词法": lambda q: lexical_ranking(model, index, viewer, q),
        "向量": lambda q: vector_ranking(model, chunks, viewer, q),
        "RRF(k=60)": lambda q: rrf(lexical_ranking(model, index, viewer, q),
                                   vector_ranking(model, chunks, viewer, q)),
        "加权(0.5/0.5)": lambda q: weighted(lexical_ranking(model, index, viewer, q),
                                          vector_ranking(model, chunks, viewer, q)),
    }
    for label, cases in (("简单 10 题", EASY), ("硬改写 7 题", HARD), ("合计 17 题", EASY + HARD)):
        print(f"\n=== {label} ===")
        for name, ranker in methods.items():
            r = evaluate(name, cases, ranker)
            print(f"  {r['name']:<14} Recall@3 {r['recall3']}/{r['n']}  top1 {r['top1']}/{r['n']}"
                  + (f"  漏: {r['misses']}" if r["misses"] else ""))


if __name__ == "__main__":
    main()
