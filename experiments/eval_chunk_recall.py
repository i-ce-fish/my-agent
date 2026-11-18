"""R4 chunk 级召回评测：词法 / 向量 / RRF / RRF+LLM重排。

走真实管线（`src.retrieval` / `src.rerank`），不自写实现；gold 读
`tests/scenarios/recall_eval.json` 的「可接受 chunk 集合」，任一命中即算召回。

用法：python3 -m experiments.eval_chunk_recall [--no-rerank]
"""

import argparse
import json
import sys
import time
from pathlib import Path

from src.authz import can_view, load_acl, load_users, viewer_of
from src.retrieval import (ensure_vectors, lexical_ranking, ref_of, retrieve,
                           vector_ranking, visible_chunks)

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "tests" / "scenarios" / "recall_eval.json"
K = 3


def evaluate(cases, ranker):
    hit3 = top1 = 0
    misses = []
    started = time.time()
    for case in cases:
        gold = set(case["gold"])
        top = [ref_of(h) for h in ranker(case["q"])[:K]]
        if top and top[0] in gold:
            top1 += 1
        if gold & set(top):
            hit3 += 1
        else:
            misses.append((case["id"], case["q"], sorted(gold), top))
    elapsed = int((time.time() - started) * 1000)
    return {"recall3": hit3, "top1": top1, "n": len(cases), "misses": misses, "ms": elapsed}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-rerank", action="store_true", help="跳过 RRF+重排 这一路（不调用模型）")
    args = parser.parse_args(argv)

    from sentence_transformers import SentenceTransformer

    spec = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    index = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))
    users = load_users(ROOT / "docs/fixtures/users.json")
    load_acl(ROOT / "docs/fixtures/acl.json")
    viewer = viewer_of(users, spec["viewer"])
    chunks = visible_chunks(index, viewer)
    chunks, cold, degraded = ensure_vectors(chunks)
    if degraded or cold:
        print(f"[警告] 向量不可用或缺失：degraded={degraded} cold={cold}，请先重跑入库")
        return 1

    model = SentenceTransformer("BAAI/bge-small-zh-v1.5", device="cpu")
    encode = lambda texts: [list(map(float, v)) for v in model.encode(list(texts), normalize_embeddings=True)]

    def vector_only(question):
        return vector_ranking(chunks, encode([question])[0])

    def rrf_only(question):
        return retrieve(index, question, viewer, limit=8, embed=encode)[0]

    methods = {
        "词法": lambda q: lexical_ranking(index, q, viewer),
        "向量": vector_only,
        "RRF(k=60)": rrf_only,
    }
    if not args.no_rerank:
        from src.search import make_completer, search
        from src.chat import load_config

        complete = make_completer(load_config(ROOT / ".env"))
        methods["RRF+重排"] = lambda q: search(index, q, viewer, K, complete)[0]

    print(f"granularity=chunk  K={K}  viewer={spec['viewer']}  chunks={len(chunks)}  "
          f"model={index.get('embed')}")
    for label, split in (("简单 10 题", "easy"), ("硬改写 7 题", "hard"), ("合计 17 题", None)):
        cases = [c for c in spec["cases"] if split is None or c["split"] == split]
        print(f"\n=== {label} ===")
        for name, ranker in methods.items():
            r = evaluate(cases, ranker)
            print(f"  {name:<10} Recall@3 {r['recall3']}/{r['n']}  top1 {r['top1']}/{r['n']}"
                  f"  耗时 {r['ms']}ms")
            for case_id, q, gold, top in r["misses"]:
                print(f"      漏 {case_id} 「{q}」")
                print(f"        gold={gold}")
                print(f"        top3={top}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
