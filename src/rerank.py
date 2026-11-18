"""对 RRF 前 N 个候选做 LLM 打分重排（DEC-10）。

约束：只重排已过滤的候选；温度 0；超时/解析失败一律按原顺序降级并显式标记。
"""

import re
import time

from src.retrieval import ref_of

RERANK_TOP_N = 8
RERANK_TIMEOUT = 8
CANDIDATE_RE = re.compile(r"[A-Za-z0-9_\-/\.]+#[0-9a-f]{10}")


class RerankError(Exception):
    """重排调用失败：降级用，不抛给用户。"""


def build_messages(question, hits):
    lines = [
        f"{ref_of(hit)} | {hit['text'].strip().splitlines()[0][:80]}"
        for hit in hits
    ]
    system = (
        "你是检索结果排序器。只输出候选编号，一行一个，按与问题相关的顺序排列。"
        "不要解释，不要输出候选之外的内容。"
    )
    user = f"问题：{question}\n\n候选：\n" + "\n".join(lines)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def parse_order(answer, hits):
    """把模型输出收敛成候选 ref 列表：未知编号丢弃，缺失的按原顺序补在后面。"""
    known = {ref_of(hit) for hit in hits}
    ordered, seen = [], set()
    for ref in CANDIDATE_RE.findall(answer):
        if ref in known and ref not in seen:
            seen.add(ref)
            ordered.append(ref)
    if not ordered:
        return []
    for ref in [ref_of(hit) for hit in hits]:
        if ref not in seen:
            ordered.append(ref)
    return ordered


def rerank(question, hits, complete, top_n=RERANK_TOP_N):
    """返回 (重排后的 hits, info)。info: applied / degraded / why / latency_ms。"""
    info = {"applied": False, "degraded": False, "why": "", "latency_ms": 0}
    if len(hits) <= 1 or top_n <= 0:
        info["why"] = "候选不足"
        return hits, info

    head, tail = hits[:top_n], hits[top_n:]
    started = time.time()
    try:
        answer = complete(build_messages(question, head))
    except RerankError as exc:
        info.update(degraded=True, why=str(exc)[:120])
        return hits, info

    info["latency_ms"] = int((time.time() - started) * 1000)
    order = parse_order(answer, head)
    if not order:
        info.update(degraded=True, why="模型输出里没有候选编号")
        return hits, info

    by_ref = {ref_of(hit): hit for hit in head}
    info["applied"] = True
    return [by_ref[ref] for ref in order] + tail, info
