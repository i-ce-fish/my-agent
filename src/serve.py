"""HTTP 服务：POST /ask，SSE 流式输出回答（R7）。

- 对外只暴露 POST /ask（DEC-23），body 字段与 CLI 参数一一对应。
- 鉴权：Authorization: Bearer <token>；无 token 401，token 不符 403（DEC-20）。
- SSE 帧：data: {"type": "delta"|"ref"|"done"|"error", ...}；error 为终止帧，
  异常不用 done 收尾，error 帧必带 reason（DEC-21）。
- 流式出口为独立的 chat_completion_stream（DEC-22），非流式路径一行不动。
"""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
from pathlib import Path

from src.ask import (REWRITE_TIMEOUT, RERANK_TIMEOUT, TRACE_PATH, answer_question,
                     chat_completion, chat_completion_stream,
                     remember, resolve_query, write_trace)
from src.authz import DEFAULT_ACL, DEFAULT_USERS, load_acl, load_users, viewer_of
from src.chat import ChatError, load_config
from src.embeddings import encode
from src.ingest import DEFAULT_INDEX, load_index
from src import judge as judge_mod
from src.memory import DEFAULT_SESSIONS, load_turns, session_path
from src.rerank import RerankError, rerank

ROOT = Path(__file__).resolve().parents[1]


class ServerDeps:
    """运行期依赖：测试可注入假实现，不触网。"""

    def __init__(self, token, config, index, users, acl, sessions_dir=DEFAULT_SESSIONS,
                 trace_path=TRACE_PATH, session_turns=None):
        self.token = token
        self.config = config
        self.index = index
        self.users = users
        self.acl = acl
        self.sessions_dir = sessions_dir
        self.trace_path = trace_path
        # session_turns(path, user) -> (turns, mismatch)；None 用 src.memory 真实现
        self.session_turns = session_turns


def sse_frame(event):
    return f"data: {json.dumps(event, ensure_ascii=False)}\r\n\r\n".encode("utf-8")


def run_question(deps, body, emit):
    """执行一次问答并按顺序 emit 帧：delta* → ref* → done，或 error（终止）。

    返回 (status, result)，status: answer / reject / deny / error。
    emit 在生成器里惰性调用，配合 HTTP 流式写出。
    """
    question = body["question"]
    user = body["user"]
    session = body.get("session")

    try:
        viewer = viewer_of(deps.users, user)
    except Exception as exc:  # 未知用户等身份错误：200 已发出，只能走流内 error 帧
        emit({"type": "error", "reason": str(exc) or exc.__class__.__name__})
        return "error", None
    path, turns, mismatch = None, [], False
    if session:
        path = session_path(deps.sessions_dir, session)
        if deps.session_turns is not None:
            turns, mismatch = deps.session_turns(path, user)
        else:
            turns, mismatch = load_turns(path, user)

    resolved, degraded = resolve_query(
        turns, question, lambda m: chat_completion(deps.config, m, timeout=REWRITE_TIMEOUT)
    )

    def rerank_complete(messages):
        try:
            return chat_completion(deps.config, messages, timeout=RERANK_TIMEOUT)
        except ChatError as exc:
            raise RerankError(str(exc)) from None

    def judge_complete(messages):
        return chat_completion(deps.config, messages, timeout=judge_mod.JUDGE_TIMEOUT)

    def rephrase(query):
        from src.ask import rephrase_query

        return rephrase_query(
            query, lambda m: chat_completion(deps.config, m, timeout=REWRITE_TIMEOUT)
        )

    def on_delta(chunk):
        if chunk:  # 过滤模型侧的空增量，减少无信息帧
            emit({"type": "delta", "text": chunk})

    def complete_stream(messages):
        for chunk in chat_completion_stream(deps.config, messages):
            yield chunk

    try:
        result = answer_question(
            deps.index,
            question,
            lambda m: chat_completion(deps.config, m),
            viewer,
            deps.acl,
            resolved=resolved,
            embed=encode,
            rerank_complete=rerank_complete,
            judge_complete=judge_complete,
            rephrase=rephrase,
            complete_stream=complete_stream,
            on_delta=on_delta,
        )
    except (ChatError, RerankError) as exc:
        emit({"type": "error", "reason": str(exc)})
        return "error", None

    for hit in result["citations"]:
        emit({
            "type": "ref",
            "id": f"{hit['doc_id']}#{hit['chunk_id']}",
            "source": hit["source"],
            "loc": f"L{hit['line_start']}-{hit['line_end']}",
        })
    if result["status"] == "answer":
        emit({"type": "done"})
    else:
        emit({"type": "error", "reason": result["reason"],
              "status": result["status"]})
    if path is not None and not mismatch:
        remember(path, session, user, question, result, viewer)
    write_trace(
        deps.trace_path, result, user, deps.config["OPENAI_MODEL"], viewer,
        session=session, rewrite={"degraded": degraded}, mismatch=mismatch,
    )
    return result["status"], result


def make_handler(deps):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # 不写访问日志到 stderr，保持 CLI 输出干净
            pass

        def _send_json(self, code, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _check_auth(self):
            header = self.headers.get("Authorization", "")
            if not header:
                self._send_json(401, {"error": "缺少 Authorization: Bearer token"})
                return False
            if header != f"Bearer {deps.token}":
                self._send_json(403, {"error": "token 无效"})
                return False
            return True

        def do_POST(self):
            if self.path != "/ask":
                self._send_json(404, {"error": f"未知路由 {self.path}，仅提供 POST /ask"})
                return
            if not self._check_auth():
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except (ValueError, UnicodeError):
                self._send_json(400, {"error": "请求体不是合法 JSON"})
                return
            if not isinstance(body, dict) or not body.get("question"):
                self._send_json(400, {"error": "缺少 question 字段"})
                return
            if not body.get("user"):
                self._send_json(400, {"error": "缺少 user 字段"})
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                run_question(deps, body, lambda event: self._write(sse_frame(event)))
            except (BrokenPipeError, ConnectionResetError):
                pass
            self.close_connection = True  # 流结束即断连，客户端不必等超时

        def _write(self, chunk):
            self.wfile.write(chunk)
            self.wfile.flush()

        def do_GET(self):
            self._send_json(404, {"error": f"未知路由 {self.path}，仅提供 POST /ask"})

    return Handler


def create_server(port, deps):
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(deps))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000, help="监听端口，默认 8000")
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--users", type=Path, default=DEFAULT_USERS)
    parser.add_argument("--acl", type=Path, default=DEFAULT_ACL)
    parser.add_argument("--sessions", type=Path, default=DEFAULT_SESSIONS)
    parser.add_argument("--trace", type=Path, default=TRACE_PATH)
    parser.add_argument("--env", type=Path, default=ROOT / ".env")
    parser.add_argument("--token", help="API token；缺省读 .env 的 API_TOKEN")
    args = parser.parse_args(argv)

    if not args.index.exists():
        print(f"[服务] 失败：索引不存在，请先运行 src.ingest 入库：{args.index}", file=sys.stderr)
        return 1
    config = load_config(args.env)
    token = args.token or config.get("API_TOKEN")
    if not token:
        print("[服务] 失败：缺少 API token（--token 或 .env 的 API_TOKEN）。", file=sys.stderr)
        return 1
    deps = ServerDeps(
        token, config, load_index(args.index), load_users(args.users), load_acl(args.acl),
        sessions_dir=args.sessions, trace_path=args.trace,
    )
    server = create_server(args.port, deps)
    print(f"[服务] 127.0.0.1:{args.port} POST /ask（SSE）", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
