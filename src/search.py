"""R4 检索入口：词法 + 向量双路，RRF 融合，LLM 重排。

用法：python3 -m src.search "部署后 502 怎么排查" --user alice
"""

import argparse
import json
from pathlib import Path
import sys
import time
import uuid

from src.ask import TRACE_PATH, chat_completion
from src.authz import (DEFAULT_ACL, DEFAULT_USERS, AuthzError, load_acl,
                      load_users, viewer_of)
from src.chat import ChatError, load_config
from src.embeddings import EmbedError
from src.ingest import DEFAULT_INDEX, IngestError, load_index
from src.rerank import RERANK_TIMEOUT, RerankError, rerank
from src.retrieval import RRF_K, ref_of, retrieve

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOP_K = 3


def make_completer(config):
    """把 chat_completion 包成重排可用的 complete，异常收敛为 RerankError。"""

    def complete(messages):
        try:
            return chat_completion(config, messages, timeout=RERANK_TIMEOUT)
        except ChatError as exc:
            raise RerankError(str(exc)) from None

    return complete


def search(index, question, viewer, top_k=DEFAULT_TOP_K, complete=None):
    """返回 (结果列表, meta)。complete 为 None 表示不重排。"""
    started = time.time()
    hits, meta = retrieve(index, question, viewer, limit=max(top_k, 8))
    meta["fusion"] = {"rrf_k": RRF_K, "candidates": len(hits)}

    if complete is not None and hits:
        hits, rerank_info = rerank(question, hits, complete)
        meta["rerank"] = rerank_info
    else:
        meta["rerank"] = {"applied": False, "degraded": False, "why": "未启用", "latency_ms": 0}

    meta["latency_ms"] = int((time.time() - started) * 1000)
    return hits[:top_k], meta


def format_human(question, user, viewer, hits, meta):
    lines = [
        f"[检索] 用户 {user}（teams: {', '.join(sorted(viewer.teams)) or '无'}）  查询：{question}"
    ]
    channels = meta["channels"]
    timings = meta["timings_ms"]
    lines.append(
        f"[通道] 词法 {channels.get('lexical_count', 0)} 条 / 向量 {channels.get('vector_count', 0)} 条"
        f" / RRF(k={meta['fusion']['rrf_k']}) 候选 {meta['fusion']['candidates']} 条"
        f"  耗时 词法 {timings.get('lexical', 0)}ms 索引向量 {timings.get('embed', 0)}ms"
        f" 查询编码 {timings.get('encode', 0)}ms 相似度 {timings.get('vector', 0)}ms"
    )
    if meta.get("embed_degraded"):
        lines.append("[降级] embed_degraded：向量模型不可用，本次仅词法召回")
    elif meta.get("embed_cold"):
        lines.append("[提示] embed_cold：索引里缺向量，本次现场编码（建议重跑入库）")
    rerank_info = meta.get("rerank", {})
    if rerank_info.get("applied"):
        lines.append(f"[重排] 已应用 LLM 打分重排，耗时 {rerank_info.get('latency_ms', 0)}ms")
    elif rerank_info.get("degraded"):
        lines.append(f"[降级] rerank_degraded：{rerank_info.get('why')}，按 RRF 顺序返回")
    if not hits:
        lines.append("[空] 没有可见的匹配 chunk（未授权内容不参与召回）")
        return "\n".join(lines)
    for pos, hit in enumerate(hits, 1):
        ranks = hit.get("ranks", {})
        bits = [f"词法#{ranks['lexical']}" if "lexical" in ranks else "词法#-"]
        bits.append(f"向量#{ranks['vector']}" if "vector" in ranks else "向量#-")
        mode = "RRF" if meta.get("fusion_mode") != "lexical_only" else "词法分"
        lines.append(
            f"[{pos}] {ref_of(hit)}  {hit['source']}  L{hit['line_start']}-{hit['line_end']}"
            f"  {' '.join(bits)}  {mode} {hit.get('rrf_score', 0):.4f}"
        )
        snippet = " ".join(hit["text"].split())[:70]
        lines.append(f"     {snippet}")
    return "\n".join(lines)


def write_trace(path, question, user, viewer, hits, meta, model, rerank_on):
    record = {
        "trace_id": uuid.uuid4().hex[:12],
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "kind": "search",
        "user": user,
        "teams": sorted(viewer.teams),
        "known": viewer.known,
        "model": model,
        "question": question,
        "results": [
            {
                "ref": ref_of(hit),
                "ranks": hit.get("ranks", {}),
                "rrf_score": round(hit.get("rrf_score", 0.0), 6),
            }
            for hit in hits
        ],
        "channels": meta["channels"],
        "timings_ms": meta["timings_ms"],
        "fusion_mode": meta.get("fusion_mode", "rrf"),
        "embed_degraded": meta["embed_degraded"],
        "embed_cold": meta["embed_cold"],
        "rerank": meta["rerank"],
        "rerank_enabled": rerank_on,
        "latency_ms": meta["latency_ms"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", help="查询，例如：部署后 502 怎么排查")
    parser.add_argument("--user", required=True, help="查询人")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K, help="返回条数，默认 3")
    parser.add_argument("--no-rerank", action="store_true", help="关闭 LLM 重排，只看 RRF 顺序")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出，便于脚本比对")
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX, help="索引文件路径")
    parser.add_argument("--trace", type=Path, default=TRACE_PATH, help="trace JSONL 路径")
    parser.add_argument("--users", type=Path, default=DEFAULT_USERS, help="用户表")
    parser.add_argument("--acl", type=Path, default=DEFAULT_ACL, help="权限表")
    args = parser.parse_args(argv)

    if not args.index.exists():
        print(f"[检索] 失败：索引不存在，请先运行 src.ingest 入库：{args.index}", file=sys.stderr)
        return 1

    try:
        index = load_index(args.index)
        users = load_users(args.users)
        load_acl(args.acl)
        viewer = viewer_of(users, args.user)
        complete = None
        model = None
        if not args.no_rerank:
            config = load_config(ROOT / ".env")
            complete = make_completer(config)
            model = config["OPENAI_MODEL"]
        hits, meta = search(index, args.question, viewer, args.top_k, complete)
    except (IngestError, AuthzError, EmbedError) as exc:
        print(f"[检索] 失败：{exc}", file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("[检索] 失败：缺少 .env（需要 OPENAI_BASE_URL / OPENAI_API_KEY），或加 --no-rerank", file=sys.stderr)
        return 1

    if args.json:
        print(
            json.dumps(
                {
                    "question": args.question,
                    "user": args.user,
                    "results": [
                        {
                            "ref": ref_of(hit),
                            "source": hit["source"],
                            "line_start": hit["line_start"],
                            "line_end": hit["line_end"],
                            "ranks": hit.get("ranks", {}),
                            "rrf_score": round(hit.get("rrf_score", 0.0), 6),
                        }
                        for hit in hits
                    ],
                    "meta": meta,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(format_human(args.question, args.user, viewer, hits, meta))
    write_trace(args.trace, args.question, args.user, viewer, hits, meta, model, complete is not None)
    return 0 if hits else 3


if __name__ == "__main__":
    sys.exit(main())
