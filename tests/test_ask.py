"""R2：检索命中、引用校验、拒答边界。不联网。"""

import unittest

from src.ask import answer_question, retrieve, split_citations, strip_citation_marks, terms
from src.authz import Viewer


def chunk(chunk_id, text, line_start=1, line_end=3, team="ops"):
    return {
        "chunk_id": chunk_id,
        "line_start": line_start,
        "line_end": line_end,
        "text": text,
        "team": team,
        "owner": "alice",
    }


VIEWER = Viewer("alice", frozenset({"ops"}), True)
ACL = {"502": {"team": "ops", "owner": "alice"}, "permissions": {"team": "all", "owner": "bob"}}


INDEX = {
    "version": 2,
    "user": "alice",
    "docs": {
        "502": {
            "source": "docs/fixtures/502.md",
            "lines": 10,
            "chunks": [
                chunk("aaaaaaaaaa", "## 第一步：看日志\n部署后出现 502，先看 nginx 错误日志。", 1, 2),
                chunk("bbbbbbbbbb", "## 第二步：查上游健康\n502 常见原因是上游进程没起来。", 3, 4),
            ],
        },
        "permissions": {
            "source": "docs/fixtures/permissions.md",
            "lines": 8,
            "chunks": [chunk("cccccccccc", "## 权限\n团队权限按角色分配，管理员可授权。", 1, 2, team="all")],
        },
    },
}


class TermsTest(unittest.TestCase):
    def test_keeps_numbers_and_cjk_bigrams(self):
        words, bigrams = terms("部署后 502 怎么排查")
        self.assertEqual(words, ["502"])
        self.assertIn("部署", bigrams)
        self.assertIn("排查", bigrams)

    def test_empty_question_has_no_terms(self):
        self.assertEqual(terms("？？！"), ([], []))


class RetrieveTest(unittest.TestCase):
    def test_hits_are_ranked_by_keyword_overlap(self):
        hits = retrieve(INDEX, "部署后 502 怎么排查", VIEWER)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["doc_id"], "502")
        self.assertGreaterEqual(hits[0]["score"], hits[-1]["score"])

    def test_unrelated_question_returns_nothing(self):
        self.assertEqual(retrieve(INDEX, "公司年会在哪办", VIEWER), [])

    def test_empty_question_returns_nothing(self):
        self.assertEqual(retrieve(INDEX, "？", VIEWER), [])


class CitationTest(unittest.TestCase):
    def test_valid_and_invented_refs_are_separated(self):
        hits = retrieve(INDEX, "部署后 502 怎么排查", VIEWER)
        valid, invalid = split_citations("先看日志（502#aaaaaaaaaa），再看（502#ffffffffff）", hits)
        self.assertEqual([h["chunk_id"] for h in valid], ["aaaaaaaaaa"])
        self.assertEqual(invalid, ["502#ffffffffff"])

    def test_duplicate_ref_kept_once_in_order(self):
        hits = retrieve(INDEX, "部署后 502 怎么排查", VIEWER)
        valid, _ = split_citations(
            "（502#bbbbbbbbbb）第一句（502#aaaaaaaaaa）第二句（502#bbbbbbbbbb）", hits
        )
        self.assertEqual([h["chunk_id"] for h in valid], ["bbbbbbbbbb", "aaaaaaaaaa"])

    def test_marks_are_stripped_from_answer_text(self):
        self.assertEqual(
            strip_citation_marks("先看日志（502#aaaaaaaaaa）。"), "先看日志。"
        )


class AnswerTest(unittest.TestCase):
    def test_no_hits_rejects_without_calling_model(self):
        def boom(_messages):
            raise AssertionError("不该调用模型")

        result = answer_question(INDEX, "公司年会在哪办", boom, VIEWER, ACL)
        self.assertEqual(result["status"], "reject")
        self.assertEqual(result["citations"], [])

    def test_model_rejects_when_material_is_thin(self):
        result = answer_question(INDEX, "部署后 502 怎么排查", lambda _m: "拒答", VIEWER, ACL)
        self.assertEqual(result["status"], "reject")
        self.assertEqual(result["citations"], [])

    def test_answer_without_citation_falls_back_to_reject(self):
        result = answer_question(
            INDEX, "部署后 502 怎么排查", lambda _m: "先检查上游进程是否启动。", VIEWER, ACL
        )
        self.assertEqual(result["status"], "reject")
        self.assertIn("没有给出任何可核对的引用", result["reason"])

    def test_cited_answer_returns_citations_and_clean_text(self):
        result = answer_question(
            INDEX,
            "部署后 502 怎么排查",
            lambda _m: "先看 nginx 错误日志（502#aaaaaaaaaa），再查上游健康（502#bbbbbbbbbb）。",
            VIEWER,
            ACL,
        )
        self.assertEqual(result["status"], "answer")
        self.assertNotIn("#", result["answer"])
        self.assertEqual(
            [c["chunk_id"] for c in result["citations"]], ["aaaaaaaaaa", "bbbbbbbbbb"]
        )
        self.assertTrue(all(c["source"] for c in result["citations"]))

    def test_invented_only_citation_rejects(self):
        result = answer_question(
            INDEX, "部署后 502 怎么排查", lambda _m: "看日志就行（502#ffffffffff）。", VIEWER, ACL
        )
        self.assertEqual(result["status"], "reject")
        self.assertEqual(result["invalid_refs"], ["502#ffffffffff"])


if __name__ == "__main__":
    unittest.main()
