"""R5：会话记忆落盘、历史文本化、指代消解降级。不联网。"""

import json
import tempfile
import unittest
from pathlib import Path

from src.ask import resolve_query, rewrite_messages, write_trace
from src.memory import (MemoryError, append_turn, clip, format_history,
                       load_turns, session_path)


def turn(q="问题", answer="答案", status="answer", refs=("502#aaaaaaaaaa",)):
    return {"q": q, "answer": answer, "status": status, "refs": list(refs),
            "resolved": q, "teams": ["ops"], "ts": "2026-11-24T00:00:00+0000"}


class SessionPathTest(unittest.TestCase):
    def test_id_becomes_json_file(self):
        self.assertEqual(session_path(Path("s"), "demo1"), Path("s/demo1.json"))

    def test_traversal_and_empty_ids_are_rejected(self):
        for bad in ("../etc/passwd", "a/b", "", None, "x" * 65, "中文"):
            with self.subTest(bad=bad), self.assertRaises(MemoryError):
                session_path(Path("s"), bad)


class LoadTurnsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "demo1.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_is_empty_history(self):
        self.assertEqual(load_turns(self.path, "alice"), ([], False))

    def test_corrupted_file_is_empty_history_not_crash(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(load_turns(self.path, "alice"), ([], False))
        self.path.write_text('["list"]', encoding="utf-8")
        self.assertEqual(load_turns(self.path, "alice"), ([], False))

    def test_other_user_history_is_dropped_and_flagged(self):
        append_turn(self.path, "demo1", "alice", turn())
        turns, mismatch = load_turns(self.path, "bob")
        self.assertEqual(turns, [])
        self.assertTrue(mismatch)


class AppendTurnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "s" / "demo1.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_keeps_only_last_n_turns(self):
        for i in range(5):
            append_turn(self.path, "demo1", "alice", turn(q=f"q{i}"), keep=3)
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual([t["q"] for t in payload["turns"]], ["q2", "q3", "q4"])
        self.assertEqual(payload["user"], "alice")

    def test_append_over_other_users_file_starts_fresh(self):
        append_turn(self.path, "demo1", "alice", turn(q="alice 的问句"))
        append_turn(self.path, "demo1", "bob", turn(q="bob 的问句"))
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual([t["q"] for t in payload["turns"]], ["bob 的问句"])

    def test_unwritable_path_raises_memory_error(self):
        blocked = Path(self.tmp.name) / "file"
        blocked.write_text("x", encoding="utf-8")
        with self.assertRaises(MemoryError):
            append_turn(blocked / "sub" / "demo1.json", "demo1", "alice", turn())

    def test_clip_truncates_long_answer(self):
        self.assertEqual(clip("a" * 5, limit=3), "aaa…")


class FormatHistoryTest(unittest.TestCase):
    def test_reject_turn_keeps_no_answer_text(self):
        text = format_history([turn(q="公司年会在哪办", answer="我猜在酒店", status="reject", refs=())])
        self.assertIn("公司年会在哪办", text)
        self.assertNotIn("我猜在酒店", text)
        self.assertIn("status=reject", text)

    def test_answer_turn_carries_refs(self):
        text = format_history([turn(q="部署后 502 怎么排查")])
        self.assertIn("502#aaaaaaaaaa", text)
        self.assertIn("status=answer", text)


class ResolveQueryTest(unittest.TestCase):
    def test_no_history_does_not_call_model(self):
        def boom(_messages):
            raise AssertionError("无历史不应调用模型")

        self.assertEqual(resolve_query([], "那如果还是不行呢", boom), ("那如果还是不行呢", False))

    def test_model_failure_degrades_to_original(self):
        def boom(_messages):
            raise TimeoutError("超时")

        self.assertEqual(resolve_query([turn()], "那如果还是不行呢", boom), ("那如果还是不行呢", True))

    def test_empty_or_blank_output_degrades(self):
        for raw in ("", "   \n ", None):
            with self.subTest(raw=raw):
                self.assertEqual(
                    resolve_query([turn()], "还是不行", lambda _m, raw=raw: raw), ("还是不行", True)
                )

    def test_first_line_is_used_and_quotes_stripped(self):
        reply = "「502 三步排查后仍不行怎么办」\n解释：补充了 502"
        self.assertEqual(
            resolve_query([turn()], "那如果还是不行呢", lambda _m: reply),
            ("502 三步排查后仍不行怎么办", False),
        )

    def test_prompt_carries_history_but_not_chunks(self):
        messages = rewrite_messages([turn(q="部署后 502 怎么排查")], "那如果还是不行呢")
        joined = json.dumps(messages, ensure_ascii=False)
        self.assertIn("部署后 502 怎么排查", joined)
        self.assertIn("那如果还是不行呢", joined)


class WriteTraceTest(unittest.TestCase):
    def test_session_and_rewrite_fields_are_recorded(self):
        result = {
            "question": "那如果还是不行呢",
            "resolved_query": "502 三步排查后仍不行怎么办",
            "retrieved": [],
            "status": "reject",
            "answer": "",
            "citations": [],
            "invalid_refs": [],
            "acl_blocked": 0,
            "acl_dropped": 0,
            "latency_ms": 1,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.jsonl"
            write_trace(path, result, "alice", "m", session="demo1",
                        rewrite={"degraded": True}, mismatch=True)
            record = json.loads(path.read_text(encoding="utf-8").strip())
        self.assertEqual(record["session_id"], "demo1")
        self.assertEqual(record["resolved_query"], "502 三步排查后仍不行怎么办")
        self.assertTrue(record["rewrite_degraded"])
        self.assertTrue(record["session_user_mismatch"])


if __name__ == "__main__":
    unittest.main()
