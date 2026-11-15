"""R3：权限边界——身份、ACL 真源、双轨过滤与 fail-closed。不联网。"""

import json
from pathlib import Path
import tempfile
import unittest

from src.ask import answer_question, search, verify_acl
from src.authz import AuthzError, can_view, load_acl, load_users, teams_of
from src.ingest import IngestError, run


def write(root, name, text):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


INDEX = {
    "version": 2,
    "user": "alice",
    "acl_fingerprint": "x",
    "docs": {
        "502": {
            "source": "docs/fixtures/502.md",
            "lines": 4,
            "chunks": [
                {
                    "chunk_id": "aaaaaaaaaa",
                    "line_start": 1,
                    "line_end": 2,
                    "text": "## 第一步\n部署后出现 502，先看 nginx 错误日志。",
                    "team": "ops",
                    "owner": "alice",
                }
            ],
        },
        "runbook": {
            "source": "docs/fixtures/runbook.md",
            "lines": 4,
            "chunks": [
                {
                    "chunk_id": "bbbbbbbbbb",
                    "line_start": 1,
                    "line_end": 2,
                    "text": "## 发布\n灰度发布前确认监控大盘无告警。",
                    "team": "sre",
                    "owner": "dave",
                }
            ],
        },
    },
}
ACL = {
    "502": {"team": "ops", "owner": "alice"},
    "runbook": {"team": "sre", "owner": "dave"},
}
USERS = {"alice": ["ops"], "bob": ["all"], "dave": ["sre", "ops"]}


class IdentityTest(unittest.TestCase):
    def test_teams_come_from_users_table(self):
        self.assertEqual(teams_of(USERS, "dave"), {"sre", "ops"})

    def test_unknown_user_has_no_teams_and_does_not_raise(self):
        self.assertEqual(teams_of(USERS, "carol"), set())

    def test_all_team_is_visible_to_everyone(self):
        self.assertTrue(can_view({"team": "all"}, set()))
        self.assertFalse(can_view({"team": "ops"}, {"all"}))
        self.assertTrue(can_view({"team": "ops"}, {"ops"}))

    def test_unregistered_doc_is_never_visible(self):
        self.assertFalse(can_view(None, {"ops", "all", "sre"}))


class TwoLayerTest(unittest.TestCase):
    def test_first_layer_hides_other_teams_and_counts_them(self):
        hits, blocked = search(INDEX, "部署后 502 怎么排查", {"all"})
        self.assertEqual(hits, [])
        self.assertEqual(blocked, 1)

    def test_union_of_teams_is_allowed(self):
        hits, blocked = search(INDEX, "灰度发布 监控", {"sre", "ops"})
        self.assertEqual([h["doc_id"] for h in hits], ["runbook"])
        self.assertEqual(blocked, 0)

    def test_second_layer_drops_hit_when_copy_disagrees_with_acl(self):
        hits, _ = search(INDEX, "部署后 502 怎么排查", {"ops"})
        tampered_acl = {"502": {"team": "sre", "owner": "alice"}}
        kept, dropped = verify_acl(hits, {"ops"}, tampered_acl)
        self.assertEqual(kept, [])
        self.assertEqual(dropped[0]["why"], "acl_deny")

    def test_second_layer_flags_mismatch_between_copy_and_truth(self):
        hits, _ = search(INDEX, "部署后 502 怎么排查", {"ops"})
        # acl 说 502 属于 ops，索引副本被篡改成 all → 第一层放行，第二层拦下
        hits[0]["team"] = "all"
        kept, dropped = verify_acl(hits, {"ops"}, ACL)
        self.assertEqual(kept, [])
        self.assertEqual(dropped[0]["why"], "acl_mismatch")


class DenyVsRejectTest(unittest.TestCase):
    def test_no_permission_returns_deny_not_reject(self):
        def boom(_messages):
            raise AssertionError("不该调用模型")

        result = answer_question(INDEX, "部署后 502 怎么排查", boom, set(), ACL)
        self.assertEqual(result["status"], "deny")
        self.assertEqual(result["answer"], "无可见资料")
        self.assertEqual(result["citations"], [])
        self.assertGreaterEqual(result["acl_blocked"], 1)

    def test_deny_text_does_not_leak_titles_or_excerpts(self):
        result = answer_question(INDEX, "部署后 502 怎么排查", lambda _m: "", set(), ACL)
        blob = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("nginx", blob)
        self.assertNotIn("aaaaaaaaaa", blob)

    def test_no_hits_anywhere_still_rejects(self):
        result = answer_question(INDEX, "公司年会在哪办", lambda _m: "", {"ops"}, ACL)
        self.assertEqual(result["status"], "reject")
        self.assertEqual(result["answer"], "拒答")

    def test_authorized_user_still_gets_answer(self):
        result = answer_question(
            INDEX,
            "部署后 502 怎么排查",
            lambda _m: "先看 nginx 错误日志（502#aaaaaaaaaa）。",
            {"ops"},
            ACL,
        )
        self.assertEqual(result["status"], "answer")
        self.assertEqual([c["chunk_id"] for c in result["citations"]], ["aaaaaaaaaa"])


class AclFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "docs"
        self.index = Path(self.tmp.name) / "index.json"
        write(self.root, "a.md", "# A\n\n这是 A 文档的内容，足够长。")

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_acl_file_fails_loudly(self):
        with self.assertRaises(IngestError):
            run(self.root, "alice", self.index)

    def test_entry_without_team_fails_loudly(self):
        write(self.root, "acl.json", json.dumps({"a": {"owner": "alice"}}))
        with self.assertRaises(AuthzError):
            load_acl(self.root / "acl.json")

    def test_chunk_carries_team_and_owner(self):
        write(self.root, "acl.json", json.dumps({"a": {"team": "ops", "owner": "alice"}}))
        run(self.root, "alice", self.index)
        data = json.loads(self.index.read_text(encoding="utf-8"))
        chunk = data["docs"]["a"]["chunks"][0]
        self.assertEqual((chunk["team"], chunk["owner"]), ("ops", "alice"))
        self.assertEqual(data["version"], 2)

    def test_users_file_teams_are_validated(self):
        write(self.root, "users.json", json.dumps({"alice": "ops"}))
        with self.assertRaises(AuthzError):
            load_users(self.root / "users.json")


if __name__ == "__main__":
    unittest.main()
