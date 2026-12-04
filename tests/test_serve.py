"""R7 HTTP/SSE 服务测试：鉴权（DEC-20）、SSE 帧协议（DEC-21）、单路由（DEC-23）。

模型链路用 mock 注入，不触网。
"""

import json
from unittest import mock
import unittest
from urllib import error, request

from src.serve import ServerDeps, create_server
import src.serve as serve_mod


def make_deps(tmp, token="test-token"):
    return ServerDeps(
        token=token,
        config={"OPENAI_MODEL": "stub-model"},
        index={"docs": {}},
        users={},
        acl={},
        sessions_dir=tmp,
        trace_path=tmp / "trace.jsonl",
        session_turns=lambda path, user: ([], False),
    )


def post(port, payload, token=None, raw_body=None):
    data = raw_body if raw_body is not None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    req = request.Request(
        f"http://127.0.0.1:{port}/ask", data=data, headers=headers, method="POST"
    )
    try:
        with request.urlopen(req, timeout=10) as response:
            return response.status, response.read().decode("utf-8")
    except error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def parse_sse(text):
    events = []
    for block in text.split("\r\n\r\n"):
        for line in block.split("\r\n"):
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


class ServeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile

        cls.tmp = tempfile.TemporaryDirectory()
        from pathlib import Path

        cls.deps = make_deps(Path(cls.tmp.name))
        cls.server = create_server(0, cls.deps)
        cls.port = cls.server.server_address[1]
        import threading

        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    # ---- 鉴权（DEC-20）----

    def test_missing_token_401(self):
        code, body = post(self.port, {"question": "q", "user": "alice"}, token=None)
        self.assertEqual(code, 401)
        self.assertIn("error", json.loads(body))

    def test_wrong_token_403(self):
        code, body = post(self.port, {"question": "q", "user": "alice"}, token="bad")
        self.assertEqual(code, 403)
        self.assertIn("error", json.loads(body))

    # ---- 路由与参数（DEC-23）----

    def test_unknown_route_404(self):
        req = request.Request(
            f"http://127.0.0.1:{self.port}/nope",
            data=b"{}", headers={"Authorization": "Bearer test-token"}, method="POST",
        )
        with self.assertRaises(error.HTTPError) as ctx:
            request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 404)

    def test_bad_json_400(self):
        code, _ = post(self.port, None, token="test-token", raw_body=b"{not json")
        self.assertEqual(code, 400)

    def test_missing_question_400(self):
        code, _ = post(self.port, {"user": "alice"}, token="test-token")
        self.assertEqual(code, 400)

    def test_missing_user_400(self):
        code, _ = post(self.port, {"question": "q"}, token="test-token")
        self.assertEqual(code, 400)

    # ---- SSE 帧协议（DEC-21）----

    def _patch_pipeline(self, answer_status="answer"):
        hits = [{"doc_id": "502", "chunk_id": "6fd2801f6e", "source": "502.md",
                 "line_start": 5, "line_end": 8}]
        result = {
            "question": "q", "resolved_query": "q",
            "retrieved": [{"ref": "502#6fd2801f6e", "score": 1}],
            "invalid_refs": [], "acl_blocked": 0, "acl_dropped": [],
            "judge": None, "retries": [], "latency_ms": 1,
            "status": answer_status,
            "answer": "你好世界" if answer_status == "answer" else "拒答",
            "citations": hits if answer_status == "answer" else [],
            "reason": "" if answer_status == "answer" else "库里没有命中任何材料",
        }

        def fake_answer(index, question, complete, viewer, acl, **kwargs):
            on_delta = kwargs.get("on_delta")
            if on_delta:
                on_delta("你好")
                on_delta("世界")
            return result

        return mock.patch.multiple(
            serve_mod,
            resolve_query=lambda turns, q, complete: (q, False),
            answer_question=fake_answer,
            write_trace=lambda *a, **k: None,
            remember=lambda *a, **k: None,
        )

    def test_answer_frames_delta_ref_done(self):
        with self._patch_pipeline("answer"):
            code, body = post(self.port, {"question": "q", "user": "alice"},
                              token="test-token")
        self.assertEqual(code, 200)
        events = parse_sse(body)
        self.assertEqual([e["type"] for e in events], ["delta", "delta", "ref", "done"])
        self.assertEqual(events[1]["text"], "世界")
        self.assertEqual(events[2]["id"], "502#6fd2801f6e")

    def test_reject_ends_with_error_not_done(self):
        with self._patch_pipeline("reject"):
            code, body = post(self.port, {"question": "q", "user": "alice"},
                              token="test-token")
        self.assertEqual(code, 200)
        events = parse_sse(body)
        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("reason", events[-1])
        self.assertNotIn("done", [e["type"] for e in events])

    def test_model_error_mid_stream_is_terminal_error(self):
        def fake_answer(index, question, complete, viewer, acl, **kwargs):
            kwargs["on_delta"]("半截")
            from src.chat import ChatError

            raise ChatError("接口 60s 内没有返回，已显示的回答可能不完整。")

        with mock.patch.multiple(
            serve_mod,
            resolve_query=lambda turns, q, complete: (q, False),
            answer_question=fake_answer,
            write_trace=lambda *a, **k: None,
        ):
            code, body = post(self.port, {"question": "q", "user": "alice"},
                              token="test-token")
        self.assertEqual(code, 200)
        events = parse_sse(body)
        self.assertEqual([e["type"] for e in events], ["delta", "error"])
        self.assertIn("不完整", events[-1]["reason"])


if __name__ == "__main__":
    unittest.main()
