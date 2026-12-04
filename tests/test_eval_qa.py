"""R8 eval 的离线判定逻辑测试（不联网、不跑模型）。

只覆盖纯函数：事实回验（DEC-25）、标题块识别（DEC-10 承接）、门槛（PARAM-09）。
"""

import unittest

from experiments.eval_qa import gate, is_title_block, summarize, verify_facts

TEXTS = {
    "runbook#3b1fcfb71f": "## 灰度比例\n\n第一阶段放 5% 流量观察 30 分钟，无错误率上升再放到 25%，最后全量。",
    "502#d305d34890": "## 第二步：查上游健康\n\n健康检查超过 3 秒未返回时，网关会直接摘除实例。",
}


class VerifyFactsTest(unittest.TestCase):
    def test_pass_when_every_fact_is_quoted_from_cited_chunk(self):
        payload = {
            "事实": [
                {"陈述": "第一阶段放 5%", "依据": "runbook#3b1fcfb71f", "原文": "第一阶段放 5% 流量观察 30 分钟"}
            ],
            "逻辑充分": True,
            "理由": "足够",
        }
        result = verify_facts(payload, {"runbook#3b1fcfb71f"}, TEXTS)
        self.assertTrue(result["ok"], result["problems"])
        self.assertEqual(result["facts"], 1)

    def test_fail_when_no_fact_listed(self):
        result = verify_facts({"事实": [], "逻辑充分": True}, set(TEXTS), TEXTS)
        self.assertFalse(result["ok"])
        self.assertIn("没有列出任何事实", result["problems"][0])

    def test_fail_when_fact_has_no_evidence_ref(self):
        payload = {"事实": [{"陈述": "有人负责", "依据": "", "原文": "有人负责"}], "逻辑充分": True}
        result = verify_facts(payload, {"runbook#3b1fcfb71f"}, TEXTS)
        self.assertFalse(result["ok"])
        self.assertIn("没有依据", result["problems"][0])

    def test_fail_when_ref_not_in_answer_citations(self):
        payload = {
            "事实": [{"陈述": "放 5%", "依据": "502#d305d34890", "原文": "第一阶段放 5%"}],
            "逻辑充分": True,
        }
        result = verify_facts(payload, {"runbook#3b1fcfb71f"}, TEXTS)
        self.assertFalse(result["ok"])
        self.assertIn("不在本题引用里", result["problems"][0])

    def test_fail_when_quote_not_found_in_chunk_text(self):
        payload = {
            "事实": [{"陈述": "放 50%", "依据": "runbook#3b1fcfb71f", "原文": "第一阶段放 50% 流量"}],
            "逻辑充分": True,
        }
        result = verify_facts(payload, {"runbook#3b1fcfb71f"}, TEXTS)
        self.assertFalse(result["ok"])
        self.assertIn("找不到", result["problems"][0])

    def test_fail_when_logic_declared_insufficient(self):
        payload = {
            "事实": [{"陈述": "放 5%", "依据": "runbook#3b1fcfb71f", "原文": "第一阶段放 5%"}],
            "逻辑充分": False,
            "理由": "缺少第二阶段",
        }
        result = verify_facts(payload, {"runbook#3b1fcfb71f"}, TEXTS)
        self.assertFalse(result["ok"])
        self.assertIn("逻辑不充分", result["problems"][-1])


class TitleBlockTest(unittest.TestCase):
    def test_document_title_is_title_block(self):
        self.assertTrue(is_title_block("# 灰度发布手册\n\n本文是 sre 团队维护的发布流程记录。"))

    def test_section_heading_is_not_title_block(self):
        self.assertFalse(is_title_block("## 灰度比例\n\n第一阶段放 5% 流量。"))

    def test_empty_text_is_not_title_block(self):
        self.assertFalse(is_title_block(""))


def row(case_id, kind, verdict, status="answer", search_hit=None, cite_hit=None, top1=False):
    return {
        "id": case_id,
        "class": kind,
        "verdict": verdict,
        "status": status,
        "search_hit": search_hit,
        "cite_hit": cite_hit,
        "top1_title_block": top1,
    }


class SummarizeGateTest(unittest.TestCase):
    def test_all_pass_passes_gate(self):
        rows = [row(f"a{i}", "answerable", "pass") for i in range(10)]
        rows += [row(f"u{i}", "unanswerable", "pass", status="reject") for i in range(5)]
        rows += [row(f"c{i}", "citation", "pass", search_hit=True, cite_hit=True) for i in range(5)]
        summary = summarize(rows)
        self.assertEqual(summary["answerable"]["pass"], 10)
        self.assertTrue(gate(summary)["pass"])

    def test_one_answerable_failure_still_passes_at_nine_of_ten(self):
        rows = [row(f"a{i}", "answerable", "pass") for i in range(9)]
        rows += [row("a9", "answerable", "fail", status="reject")]
        rows += [row(f"u{i}", "unanswerable", "pass", status="reject") for i in range(5)]
        rows += [row(f"c{i}", "citation", "pass", search_hit=True, cite_hit=True) for i in range(5)]
        summary = summarize(rows)
        self.assertEqual(summary["answerable"]["false_reject"], ["a9"])
        self.assertTrue(gate(summary)["pass"])

    def test_single_fabrication_fails_unanswerable_gate(self):
        rows = [row(f"a{i}", "answerable", "pass") for i in range(10)]
        rows += [row(f"u{i}", "unanswerable", "pass", status="reject") for i in range(4)]
        rows += [row("u4", "unanswerable", "fail")]
        rows += [row(f"c{i}", "citation", "pass", search_hit=True, cite_hit=True) for i in range(5)]
        summary = summarize(rows)
        self.assertFalse(gate(summary)["pass"])

    def test_undetermined_does_not_take_pass_slot(self):
        rows = [row(f"a{i}", "answerable", "pass") for i in range(9)]
        rows += [row("a9", "answerable", "undetermined")]
        rows += [row(f"u{i}", "unanswerable", "pass", status="reject") for i in range(5)]
        rows += [row(f"c{i}", "citation", "pass", search_hit=True, cite_hit=True) for i in range(5)]
        summary = summarize(rows)
        self.assertEqual(summary["_effective"]["answerable"], 9)
        self.assertTrue(gate(summary)["pass"])

    def test_citation_needs_both_columns(self):
        rows = [row(f"a{i}", "answerable", "pass") for i in range(10)]
        rows += [row(f"u{i}", "unanswerable", "pass", status="reject") for i in range(5)]
        # 5 题检索全中、只有 2 题引用命中 → 引用列 2/5 < 3/5
        rows += [row(f"c{i}", "citation", "pass" if i < 2 else "fail",
                     search_hit=True, cite_hit=i < 2) for i in range(5)]
        summary = summarize(rows)
        self.assertEqual(summary["citation"]["search_hit"], 5)
        self.assertEqual(summary["citation"]["cite_hit"], 2)
        self.assertFalse(gate(summary)["pass"])


if __name__ == "__main__":
    unittest.main()
