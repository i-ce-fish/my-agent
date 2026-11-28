"""R6：混合检索 + judge + 按因重试 + 耗尽拒答。不联网（fake embed / fake judge）。"""

import unittest

from src.ask import answer_question
from src.authz import Viewer
from src.embeddings import EmbedError


def chunk(chunk_id, text, vector, team="ops"):
    return {
        "chunk_id": chunk_id,
        "line_start": 1,
        "line_end": 2,
        "text": text,
        "team": team,
        "owner": "alice",
        "vector": vector,
    }


VIEWER = Viewer("alice", frozenset({"ops"}), True)
ACL = {"502": {"team": "ops", "owner": "alice"}}

INDEX = {
    "version": 2,
    "user": "alice",
    "docs": {
        "502": {
            "source": "docs/fixtures/502.md",
            "lines": 10,
            "chunks": [
                chunk("aaaaaaaaaa", "## 第一步：看日志\n部署后出现 502，先看 nginx 错误日志。", [1.0, 0.0]),
                chunk("bbbbbbbbbb", "## 第二步：查上游健康\n502 常见原因是上游进程没起来。", [0.9, 0.1]),
            ],
        },
        "notice": {
            "source": "docs/fixtures/notice.md",
            "lines": 5,
            "chunks": [chunk("cccccccccc", "停机窗口 凌晨两点", [0.0, 1.0], team="all")],
        },
    },
}

QUESTION_VEC = [1.0, 0.0]
OFF_TOPIC_VEC = [0.0, 1.0]


def fake_embed(texts):
    """问题/query 编码朝 QUESTION_VEC，语料已在 chunk 里带向量，这里只补缺口。"""
    if any("停机" in t for t in texts):
        return [[0.0, 1.0] for _ in texts]
    if any("502" in t or "日志" in t for t in texts):
        return [[1.0, 0.0] for _ in texts]
    return [OFF_TOPIC_VEC for _ in texts]


def broken_embed(texts):
    raise EmbedError("向量模型不可用")


def ok_answer(messages):
    return "先看错误日志（502#aaaaaaaaaa）"


def judge_ok(messages):
    return '{"相关性": 4, "覆盖性": 4, "充分性": 4, "判定": "足够"}'


def judge_bad(messages):
    return '{"相关性": 2, "覆盖性": 1, "充分性": 2, "判定": "不足"}'


def judge_boom(messages):
    raise RuntimeError("接口超时")


class AgentLoopTest(unittest.TestCase):
    def test_judge_sufficient_answers_with_citations(self):
        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, VIEWER, ACL,
            embed=fake_embed, judge_complete=judge_ok,
        )
        self.assertEqual(result["status"], "answer")
        self.assertEqual([c["chunk_id"] for c in result["citations"]], ["aaaaaaaaaa"])
        self.assertEqual(result["judge"]["verdict"], "足够")
        self.assertEqual(result["retries"], [])

    def test_insufficient_then_rewrite_retry_succeeds(self):
        calls = []

        def flaky_judge(messages):
            calls.append(1)
            return judge_ok(messages) if len(calls) > 1 else judge_bad(messages)

        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, VIEWER, ACL,
            embed=fake_embed, judge_complete=flaky_judge,
            rephrase=lambda q: "出现 502 先看哪里",
        )
        self.assertEqual(result["status"], "answer")
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["retries"][0]["action"], "rewrite")
        self.assertEqual(result["retries"][0]["query"], "出现 502 先看哪里")

    def test_exhausted_rejects_with_reason(self):
        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, VIEWER, ACL,
            embed=fake_embed, judge_complete=judge_bad,
            rephrase=lambda q: "换措辞的 502 问题",
        )
        self.assertEqual(result["status"], "reject")
        self.assertIn("不足以回答", result["reason"])
        self.assertEqual(len(result["retries"]), 2)

    def test_judge_failure_degrades_to_pass(self):
        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, VIEWER, ACL,
            embed=fake_embed, judge_complete=judge_boom,
        )
        self.assertEqual(result["status"], "answer")
        self.assertTrue(result["judge"]["degraded"])

    def test_judge_garbage_output_degrades_to_pass(self):
        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, VIEWER, ACL,
            embed=fake_embed, judge_complete=lambda m: "不是 JSON 的输出",
        )
        self.assertEqual(result["status"], "answer")
        self.assertTrue(result["judge"]["degraded"])

    def test_weak_lexical_switches_channel_before_rewrite(self):
        """词法全池 ≤1（噪声带）时，第一次重试应换向量通道而不是改写。"""
        calls = []

        def flaky_judge(messages):
            calls.append(1)
            return judge_ok(messages) if len(calls) > 2 else judge_bad(messages)

        result = answer_question(
            INDEX, "服务器那边出错了但机器没死", ok_answer, VIEWER, ACL,
            embed=fake_embed, judge_complete=flaky_judge,
            rephrase=lambda q: "换措辞的问题",
        )
        self.assertEqual(result["status"], "answer")
        self.assertEqual(result["retries"][0]["action"], "switch_channel")
        self.assertEqual(result["retries"][0]["mode"], "vector")
        self.assertEqual(result["retries"][1]["action"], "rewrite")

    def test_embed_degraded_still_answers(self):
        """向量不可用时退化为纯词法，judge 足够仍作答。"""
        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, VIEWER, ACL,
            embed=broken_embed, judge_complete=judge_ok,
        )
        self.assertEqual(result["status"], "answer")

    def test_acl_blocked_hit_reports_deny_without_retries(self):
        """库里有命中但被权限拦下（bob 场景）：报无可见资料，不进重试（DEC-16 分支③）。"""
        bob = Viewer("bob", frozenset({"all"}), True)
        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, bob,
            {"502": {"team": "ops", "owner": "alice"}, "notice": {"team": "all", "owner": "bob"}},
            embed=fake_embed, judge_complete=judge_bad,
            rephrase=lambda q: "换措辞的问题",
        )
        self.assertEqual(result["status"], "deny")
        self.assertEqual(result["answer"], "无可见资料")
        self.assertEqual(result["retries"], [])
        self.assertGreater(result["acl_blocked"], 0)

    def test_legacy_path_unchanged_without_embed(self):
        """不传 embed 走原词法路径，judge 参数被忽略。"""
        result = answer_question(
            INDEX, "部署后 502 怎么排查", ok_answer, VIEWER, ACL,
            judge_complete=judge_bad,
        )
        self.assertEqual(result["status"], "answer")
        self.assertIsNone(result["judge"])


if __name__ == "__main__":
    unittest.main()
