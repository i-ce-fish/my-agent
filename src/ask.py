"""基于本地索引回答提问，并给出可核对引用；没有依据时拒答。"""

import argparse
import json
from pathlib import Path
import re
import socket
import sys
import time
import uuid
from urllib import error, request

from src.authz import (ANONYMOUS, AuthzError, DEFAULT_ACL, DEFAULT_USERS,
                      can_view, load_acl, load_users, viewer_of)
from src.chat import ChatError, load_config
from src.embeddings import encode
from src.ingest import DEFAULT_INDEX, load_index
from src import judge as judge_mod
from src.memory import (DEFAULT_SESSIONS, MemoryError, append_turn, clip,
                       format_history, load_turns, session_path)
from src.rerank import RERANK_TIMEOUT, RerankError, rerank
from src.retrieval import retrieve as hybrid_retrieve

ROOT = Path(__file__).resolve().parents[1]
TRACE_PATH = ROOT / "trace.jsonl"
TOP_K = 5  # PARAM-01：多段排查链要覆盖到末段（实测见 architecture.md）
REWRITE_TIMEOUT = 3  # DEC-12：改写超时短于回答，失败即降级原句
REJECT_TEXT = "拒答"
NO_ACCESS_TEXT = "无可见资料"

CITATION_RE = re.compile(r"([A-Za-z0-9_\-/\.]+)#([0-9a-f]{10})")
ASCII_TERM_RE = re.compile(r"[a-z0-9]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


class AskError(Exception):
    """面向用户的提问错误。"""


def terms(text):
    """把问题拆成可比对的词：英文数字整词 + 中文二元组。"""
    lowered = text.lower()
    words = ASCII_TERM_RE.findall(lowered)
    bigrams = []
    for run in CJK_RE.findall(lowered):
        if len(run) == 1:
            bigrams.append(run)
        bigrams.extend(run[i : i + 2] for i in range(len(run) - 1))
    return words, bigrams


def score_chunk(chunk, words, bigrams):
    text = chunk["text"].lower()
    score = 0
    for word in words:
        if word in text:
            score += 3
    for bigram in bigrams:
        if bigram in text:
            score += 1
    return score


def rank_hits(index, question):
    """不带权限的排序：命中、打分、排序。权限过滤不在这层决定。"""
    words, bigrams = terms(question)
    if not words and not bigrams:
        return []
    hits = []
    for doc_id, doc in index["docs"].items():
        for chunk in doc["chunks"]:
            score = score_chunk(chunk, words, bigrams)
            if score > 0:
                hits.append(
                    {
                        "doc_id": doc_id,
                        "source": doc["source"],
                        "chunk_id": chunk["chunk_id"],
                        "line_start": chunk["line_start"],
                        "line_end": chunk["line_end"],
                        "text": chunk["text"],
                        "score": score,
                        "team": chunk.get("team"),
                        "owner": chunk.get("owner"),
                    }
                )
    hits.sort(key=lambda hit: (-hit["score"], hit["doc_id"], hit["line_start"]))
    return hits


def search(index, question, viewer=ANONYMOUS, top_k=TOP_K):
    """第一层过滤：按索引里 chunk 的 team 副本筛，未登记 team 的 chunk 一律不可见。

    返回 (可见命中, 被权限拦下的命中数)。拦下的只给计数，不给任何内容。
    """
    visible, blocked = [], 0
    for hit in rank_hits(index, question):
        entry = {"team": hit["team"]} if hit["team"] else None
        if can_view(entry, viewer):
            visible.append(hit)
        else:
            blocked += 1
    return visible[:top_k], blocked


def retrieve(index, question, viewer=ANONYMOUS, top_k=TOP_K):
    """便利函数：只要可见命中。"""
    return search(index, question, viewer, top_k)[0]


def verify_acl(hits, viewer, acl):
    """第二层：拿 acl.json 真源复核，顺带抓「索引副本与真源不一致」。

    返回 (保留的命中, 被丢弃的记录)。丢弃原因是 acl_deny 或 acl_mismatch。
    """
    kept, dropped = [], []
    for hit in hits:
        ref = f"{hit['doc_id']}#{hit['chunk_id']}"
        entry = acl.get(hit["doc_id"])
        if not can_view(entry, viewer):
            dropped.append({"ref": ref, "why": "acl_deny"})
            continue
        if entry["team"] != hit.get("team"):
            dropped.append({"ref": ref, "why": "acl_mismatch"})
            continue
        kept.append(hit)
    return kept, dropped


REWRITE_SYSTEM = (
    "你是查询改写器。把用户最后一句改写成一句简短、可单独检索的问题："
    "只补全省略的对象（例如上一轮讨论的错误码或文档主题），不复述历史内容，不解释，不加引号，"
    "不超过 30 个字。若最后一句本身已完整、或无法改写，就原样输出它。"
)

REPHRASE_SYSTEM = (
    "你是查询改写器。把给定问题换一种措辞重新表述，保持含义不变，不解释，不加引号，"
    "不超过 30 个字，只输出改写后的问题本身。"
)

MAX_RETRIES = 2  # 终局 S3：最多重试 2 次


def rewrite_messages(turns, question):
    return [
        {"role": "system", "content": REWRITE_SYSTEM},
        {
            "role": "user",
            "content": f"对话历史：\n{format_history(turns)}\n\n最后一句：{question}",
        },
    ]


def resolve_query(turns, question, complete):
    """指代消解：把本轮问句改写成独立查询（DEC-12）。

    返回 (resolved, degraded)。无历史不调用模型；失败一律退回原句并标记降级。
    """
    if not turns:
        return question, False
    try:
        raw = complete(rewrite_messages(turns, question))
    except Exception:  # 网络/超时/格式都算降级，不让改写阻塞回答
        return question, True
    lines = (raw or "").strip().splitlines()
    line = lines[0].strip().strip("「」“”\"'") if lines else ""
    if not line:
        return question, True
    return line, False


def build_messages(question, hits):
    materials = "\n\n".join(
        f"[{hit['doc_id']}#{hit['chunk_id']}] {hit['text']}" for hit in hits
    )
    system = (
        "你只根据用户提供的材料回答问题。"
        "每个结论后面用（doc_id#chunk_id）标注依据，标签必须从材料方括号里原样复制。"
        f"材料不足以回答时，只输出两个字：{REJECT_TEXT}。不要编造材料里没有的编号。"
    )
    user = f"材料：\n{materials}\n\n问题：{question}"
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _build_chat_request(config, messages, stream):
    """请求构造薄层：chat_completion 与 chat_completion_stream 共用（DEC-22）。"""
    payload = {
        "model": config["OPENAI_MODEL"],
        "messages": messages,
        "stream": stream,
        "temperature": 0,
    }
    headers = {
        "Authorization": "Bearer " + config["OPENAI_API_KEY"],
        "Content-Type": "application/json",
    }
    if stream:
        headers["Accept"] = "text/event-stream"
    return request.Request(
        config["OPENAI_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )


def chat_completion(config, messages, timeout=60):
    req = _build_chat_request(config, messages, stream=False)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        raise ChatError(f"接口返回 HTTP {exc.code}，请检查模型名或额度。") from None
    except error.URLError as exc:
        raise ChatError(f"连不上接口：{exc.reason}") from None
    except (TimeoutError, socket.timeout):
        raise ChatError(f"接口 {timeout}s 内没有返回，请重试或换模型。") from None
    except OSError as exc:
        raise ChatError(f"网络异常：{exc}") from None
    except json.JSONDecodeError:
        raise ChatError("接口返回的不是 JSON。") from None
    try:
        return body["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError):
        raise ChatError("接口响应里没有 choices[0].message.content。") from None


def chat_completion_stream(config, messages, timeout=60):
    """独立流式出口（DEC-22）：非流式 chat_completion 不动，本函数与其共用请求构造
    与 ChatError 收敛语义。生成器，逐块 yield 增量文本；任何失败抛 ChatError。"""
    req = _build_chat_request(config, messages, stream=True)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            if "text/event-stream" not in content_type.lower():
                raise ChatError("接口未返回 SSE 流，请检查 stream 支持情况。")
            event_lines = []
            for raw_line in response:
                line = raw_line.decode("utf-8").rstrip("\r\n")
                if line.startswith("data:"):
                    event_lines.append(line[5:].lstrip(" "))
                elif not line and event_lines:
                    data = "\n".join(event_lines)
                    event_lines.clear()
                    if data == "[DONE]":
                        return
                    event = json.loads(data)
                    if not isinstance(event, dict) or "error" in event:
                        raise ChatError("接口返回了流式错误事件。")
                    choices = event.get("choices", [])
                    if not isinstance(choices, list) or not choices:
                        continue
                    delta = choices[0].get("delta", {}).get("content")
                    if delta is not None:
                        if not isinstance(delta, str):
                            raise ChatError("流式响应的 content 格式错误。")
                        yield delta
            raise ChatError("响应流提前结束，未收到 [DONE]；已显示的回答可能不完整。")
    except error.HTTPError as exc:
        raise ChatError(f"接口返回 HTTP {exc.code}，请检查模型名或额度。") from None
    except error.URLError as exc:
        raise ChatError(f"连不上接口：{exc.reason}") from None
    except (TimeoutError, socket.timeout):
        raise ChatError(f"接口 {timeout}s 内没有返回，已显示的回答可能不完整。") from None
    except OSError as exc:
        raise ChatError(f"网络异常：{exc}") from None
    except (ValueError, UnicodeError, AttributeError, TypeError, IndexError):
        raise ChatError("接口响应格式错误，无法解析流式回答。") from None


def allowed_refs(hits):
    return {f"{hit['doc_id']}#{hit['chunk_id']}" for hit in hits}


def split_citations(answer, hits):
    """把内联引用拆成：合法引用（按出现顺序去重）+ 非法引用。"""
    allowed = allowed_refs(hits)
    by_ref = {f"{h['doc_id']}#{h['chunk_id']}": h for h in hits}
    valid, invalid, seen = [], [], set()
    for match in CITATION_RE.finditer(answer):
        ref = f"{match.group(1)}#{match.group(2)}"
        if ref not in allowed:
            if ref not in invalid:
                invalid.append(ref)
            continue
        if ref not in seen:
            seen.add(ref)
            valid.append(by_ref[ref])
    return valid, invalid


def strip_citation_marks(answer):
    """去掉引用标记，不留空括号和多余空格。"""
    text = CITATION_RE.sub("", answer)
    text = re.sub(r"[（(]\s*[）)]", "", text)
    text = re.sub(r"\s+([，。；：、）])", r"\1", text)
    return text.strip()


def rephrase_query(query, complete):
    """R6 重试分支①：换一种措辞重检（DEC-16）。失败返回 None，由调用方跳过。"""
    try:
        raw = complete(
            [{"role": "system", "content": REPHRASE_SYSTEM},
             {"role": "user", "content": query}]
        )
    except Exception:
        return None
    line = (raw or "").strip().splitlines()
    text = line[0].strip().strip("「」“”\"'") if line else ""
    return text or None


def answer_question(index, question, complete, viewer=ANONYMOUS, acl=None, resolved=None,
                    embed=None, rerank_complete=None, judge_complete=None, rephrase=None,
                    complete_stream=None, on_delta=None):
    """complete(messages) -> str。返回 {status, answer, citations, ...}。

    complete_stream/on_delta 为可选流式钩子（R7，DEC-22）：给出时最终回答用
    complete_stream(messages) 生成并逐块回调 on_delta(chunk)；引用拆分仍基于
    攒全的文本，行为与非流式一致。缺省 None 走原路径，调用点零改动。

    status: answer / reject（库里没有）/ deny（有命中但没权限）。
    resolved 非空时用它做检索与回答，但 `question` 仍记用户原话（DEC-12）。
    embed 为 None 走原词法路径（R2 语义，零改动）；给出 embed 则启用 R6 链路：
    混合检索 → 重排后 top5（DEC-17）→ judge（DEC-15/18）→ 按因重试 ≤2 次（DEC-16）
    → 耗尽拒答（DEC-19）。
    """
    query = resolved or question
    started = time.time()
    result = {
        "question": question,
        "resolved_query": query,
        "retrieved": [],
        "invalid_refs": [],
        "acl_blocked": 0,
        "acl_dropped": [],
        "judge": None,
        "retries": [],
        "latency_ms": 0,
    }

    if embed is None:
        hits, blocked = search(index, query, viewer)
        dropped = []
        if acl is not None:
            hits, dropped = verify_acl(hits, viewer, acl)
        result["retrieved"] = [
            {"ref": f"{h['doc_id']}#{h['chunk_id']}", "score": h["score"]} for h in hits
        ]
        result["acl_blocked"] = blocked
        result["acl_dropped"] = dropped
        return _answer_with_hits(result, query, question, hits, blocked, dropped, complete, started,
                                 complete_stream=complete_stream, on_delta=on_delta)

    # R6 链路：初始尝试 + 最多 2 次重试
    mode = "rrf"
    last_judge = None
    for attempt in range(MAX_RETRIES + 1):
        hits, meta = hybrid_retrieve(index, query, viewer, limit=max(TOP_K, 8), embed=embed, mode=mode)
        if rerank_complete is not None and hits:
            hits, _ = rerank(query, hits, rerank_complete)
        hits = hits[:TOP_K]
        dropped = []
        if acl is not None:
            hits, dropped = verify_acl(hits, viewer, acl)
        result["resolved_query"] = query
        result["retrieved"] = [
            {"ref": f"{h['doc_id']}#{h['chunk_id']}", "score": round(h.get("rrf_score", 0.0), 6)}
            for h in hits
        ]
        result["acl_dropped"] = dropped
        blocked = meta.get("acl_blocked", 0)
        result["acl_blocked"] = blocked

        if not hits:
            # 分支③：权限/语料不足，不进重试循环（DEC-16）
            if dropped or meta.get("acl_blocked", 0) > 0:
                result.update(status="deny", answer=NO_ACCESS_TEXT, citations=[],
                              reason="当前身份没有可见资料")
                result["latency_ms"] = int((time.time() - started) * 1000)
                return result
            result.update(status="reject", answer=REJECT_TEXT, citations=[],
                          reason="库里没有命中任何材料")
            result["latency_ms"] = int((time.time() - started) * 1000)
            return result

        judge_result = None
        if judge_complete is not None:
            judge_result = judge_mod.judge(query, hits, judge_complete)
            last_judge = judge_result
            if not judge_result["degraded"] and judge_result["verdict"] == judge_mod.VERDICT_INSUFFICIENT:
                # 分支③：库里有命中但被权限拦下 → 无可见资料，不进重试（重试也看不见）
                if meta.get("acl_blocked", 0) > 0:
                    result["judge"] = judge_result
                    result.update(status="deny", answer=NO_ACCESS_TEXT, citations=[],
                                  reason="当前身份没有可见资料")
                    result["latency_ms"] = int((time.time() - started) * 1000)
                    return result
                if attempt < MAX_RETRIES:
                    # 分支②：词法通道空手/池枯（实测噪声带：全池 ≤1 条）→ 换向量通道（DEC-16）
                    weak_lexical = meta["channels"].get("lexical_count", 0) <= 1
                    if weak_lexical and mode == "rrf" and not meta.get("embed_degraded"):
                        mode = "vector"
                        result["retries"].append({"action": "switch_channel", "mode": "vector"})
                        continue
                    # 分支①：有相关候选但不够格 → 换一种措辞重检
                    if rephrase is not None:
                        new_query = rephrase(query)
                        if new_query:
                            query = new_query
                            result["retries"].append({"action": "rewrite", "query": query})
                            continue
                    result["retries"].append({"action": "none", "why": "改写不可用"})
                    continue
                # 耗尽：拒答并说明（DEC-19）
                result["judge"] = last_judge
                result.update(
                    status="reject", answer=REJECT_TEXT, citations=[],
                    reason="检索到的材料不足以回答该问题（重试 2 次后仍不足）",
                )
                result["latency_ms"] = int((time.time() - started) * 1000)
                return result

        # 足够 / judge 降级放行 / 无 judge：进入回答
        result["judge"] = judge_result
        return _answer_with_hits(result, query, question, hits, blocked, dropped, complete, started,
                                 complete_stream=complete_stream, on_delta=on_delta)

    result["latency_ms"] = int((time.time() - started) * 1000)
    return result


def _answer_with_hits(result, query, question, hits, blocked, dropped, complete, started,
                      complete_stream=None, on_delta=None):
    if not hits:
        if blocked or dropped:
            result.update(
                status="deny",
                answer=NO_ACCESS_TEXT,
                citations=[],
                reason="当前身份没有可见资料",
            )
        else:
            result.update(
                status="reject", answer=REJECT_TEXT, citations=[], reason="库里没有命中任何材料"
            )
        result["latency_ms"] = int((time.time() - started) * 1000)
        return result

    if complete_stream is not None:
        chunks = []
        for chunk in complete_stream(build_messages(query, hits)):
            chunks.append(chunk)
            if on_delta is not None:
                on_delta(chunk)
        raw = "".join(chunks).strip()
    else:
        raw = complete(build_messages(query, hits))
    citations, invalid = split_citations(raw, hits)
    result["invalid_refs"] = invalid
    result["latency_ms"] = int((time.time() - started) * 1000)
    body = strip_citation_marks(raw)

    if REJECT_TEXT in raw and not citations:
        result.update(status="reject", answer=REJECT_TEXT, citations=[], reason="模型判定材料不足")
    elif not citations:
        result.update(
            status="reject",
            answer=REJECT_TEXT,
            citations=[],
            reason="答案没有给出任何可核对的引用",
        )
    else:
        result.update(status="answer", answer=body, citations=citations)
    return result


def format_human(result):
    lines = []
    for pos, retry in enumerate(result.get("retries", []), 1):
        if retry["action"] == "rewrite":
            tag = "（改写降级）" if retry.get("degraded") else ""
            lines.append(f"[重试{pos}] 改写重检：{retry.get('query', '')}{tag}")
        elif retry["action"] == "switch_channel":
            lines.append(f"[重试{pos}] 换检索通道：{retry.get('mode', '')}")
        else:
            lines.append(f"[重试{pos}] 无动作：{retry.get('why', '')}")
    if result["status"] == "deny":
        lines.append(f"[{NO_ACCESS_TEXT}] {result['reason']}（引用：无）")
        return "\n".join(lines)
    if result["status"] == "reject":
        lines.append(f"[拒答] {result['reason']}（引用：无）")
        return "\n".join(lines)
    lines.append(f"[答案] {result['answer']}")
    lines.append("[引用]")
    for hit in result["citations"]:
        lines.append(
            f"- {hit['doc_id']}#{hit['chunk_id']}  {hit['source']}  L{hit['line_start']}-{hit['line_end']}"
        )
    return "\n".join(lines)


def write_trace(path, result, user, model, viewer=ANONYMOUS, session=None, rewrite=None,
                mismatch=False):
    """写一条 trace 记录并返回它（返回值供 eval 取 trace_id，调用点行为不变）。"""
    record = {
        "trace_id": uuid.uuid4().hex[:12],
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "user": user,
        "teams": sorted(viewer.teams),
        "known": viewer.known,
        "model": model,
        "session_id": session,
        "session_user_mismatch": mismatch,
        "question": result["question"],
        "resolved_query": result.get("resolved_query", result["question"]),
        "rewrite_degraded": bool((rewrite or {}).get("degraded")),
        "retrieved": result["retrieved"],
        "status": result["status"],
        "citations": [f"{h['doc_id']}#{h['chunk_id']}" for h in result["citations"]],
        "invalid_refs": result["invalid_refs"],
        "acl_blocked": result["acl_blocked"],
        "acl_dropped": result["acl_dropped"],
        "judge": result.get("judge"),
        "retries": result.get("retries", []),
        "latency_ms": result["latency_ms"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def remember(path, session_id, user, question, result, viewer):
    """把本轮落进会话文件（DEC-11 / DEC-14 粒度）。"""
    answer = result["answer"] if result["status"] == "answer" else ""
    append_turn(
        path,
        session_id,
        user,
        {
            "q": question,
            "answer": clip(answer),
            "resolved": result.get("resolved_query", question),
            "status": result["status"],
            "refs": [f"{h['doc_id']}#{h['chunk_id']}" for h in result["citations"]],
            "teams": sorted(viewer.teams),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        },
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", help="问题，例如：部署后 502 怎么排查")
    parser.add_argument("--user", required=True, help="提问人")
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX, help="索引文件路径")
    parser.add_argument("--trace", type=Path, default=TRACE_PATH, help="trace JSONL 路径")
    parser.add_argument(
        "--users", type=Path, default=DEFAULT_USERS, help="用户表，默认 docs/fixtures/users.json"
    )
    parser.add_argument("--acl", type=Path, default=DEFAULT_ACL, help="权限表 acl.json")
    parser.add_argument("--session", help="会话 id；给出时续接历史，缺省为无状态单轮")
    parser.add_argument(
        "--sessions", type=Path, default=DEFAULT_SESSIONS, help="会话文件目录，默认 ./sessions"
    )
    parser.add_argument("--env", type=Path, default=ROOT / ".env", help="配置路径，默认 ./.env")
    args = parser.parse_args(argv)

    if not args.index.exists():
        print(f"[提问] 失败：索引不存在，请先运行 src.ingest 入库：{args.index}", file=sys.stderr)
        return 1
    try:
        index = load_index(args.index)
        users = load_users(args.users)
        acl = load_acl(args.acl)
        viewer = viewer_of(users, args.user)
        config = load_config(args.env)
        path, turns, mismatch = None, [], False
        if args.session:
            path = session_path(args.sessions, args.session)
            turns, mismatch = load_turns(path, args.user)
        resolved, degraded = resolve_query(
            turns,
            args.question,
            lambda messages: chat_completion(config, messages, timeout=REWRITE_TIMEOUT),
        )

        def rerank_complete(messages):
            try:
                return chat_completion(config, messages, timeout=RERANK_TIMEOUT)
            except ChatError as exc:
                raise RerankError(str(exc)) from None

        def judge_complete(messages):
            return chat_completion(config, messages, timeout=judge_mod.JUDGE_TIMEOUT)

        def rephrase(query):
            return rephrase_query(
                query,
                lambda messages: chat_completion(config, messages, timeout=REWRITE_TIMEOUT),
            )

        result = answer_question(
            index,
            args.question,
            lambda messages: chat_completion(config, messages),
            viewer,
            acl,
            resolved=resolved,
            embed=encode,
            rerank_complete=rerank_complete,
            judge_complete=judge_complete,
            rephrase=rephrase,
        )
        if path is not None and not mismatch:
            remember(path, args.session, args.user, args.question, result, viewer)
    except Exception as exc:  # ChatError / IngestError / AuthzError / MemoryError 都收敛成一行
        message = str(exc) if str(exc) else exc.__class__.__name__
        print(f"[提问] 失败：{message}", file=sys.stderr)
        return 1

    print(format_human(result))
    if path is not None:
        if mismatch:
            print(f"[会话] {args.session} 的使用者与历史不符，按新会话处理且不写入历史")
        if turns:
            print(f"[改写] {resolved}" + ("（降级：rewrite_degraded）" if degraded else ""))
    write_trace(
        args.trace,
        result,
        args.user,
        config["OPENAI_MODEL"],
        viewer,
        session=args.session,
        rewrite={"degraded": degraded},
        mismatch=mismatch,
    )
    if result["status"] == "answer":
        return 0
    return 3 if result["status"] == "deny" else 2


if __name__ == "__main__":
    sys.exit(main())
