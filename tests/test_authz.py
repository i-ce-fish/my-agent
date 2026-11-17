"""R3：权限边界——身份、ACL 真源、双轨过滤与 fail-closed。不联网。"""

import json
from pathlib import Path
import tempfile
import unittest

from src.ask import answer_question, search, verify_acl
from src.authz import (ANONYMOUS, AuthzError, Viewer, can_view, load_acl,
                       load_users, teams_of, viewer_of)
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
        "notice": {
            "source": "docs/fixtures/notice.md",
            "lines": 4,
            "chunks": [
                {
                    "chunk_id": "cccccccccc",
                    "line_start": 1,
                    "line_end": 2,
                    "text": "## 值班安排\n本周值班由基础设施组轮值，交接时间每天上午十点。",
                    "team": "public",
                    "owner": "alice",
                }
            ],
        },
        "permissions": {
            "source": "docs/fixtures/permissions.md",
            "lines": 4,
            "chunks": [
                {
                    "chunk_id": "dddddddddd",
                    "line_start": 1,
                    "line_end": 2,
                    "text": "## 权限粒度\n权限按团队授权，用户属于一个或多个团队。",
                    "team": "all",
                    "owner": "bob",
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
    "notice": {"team": "public", "owner": "alice"},
    "permissions": {"team": "all", "owner": "bob"},
}
USERS = {"alice": ["ops"], "bob": ["all"], "dave": ["sre", "ops"]}
ALICE = viewer_of(USERS, "alice")
BOB = viewer_of(USERS, "bob")
DAVE = viewer_of(USERS, "dave")
CAROL = viewer_of(USERS, "carol")


class IdentityTest(unittest.TestCase):
    def test_teams_come_from_users_table(self):
        self.assertEqual(teams_of(USERS, "dave"), {"sre", "ops"})

    def test_unknown_user_has_no_teams_and_does_not_raise(self):
        self.assertEqual(teams_of(USERS, "carol"), set())

    def test_public_team_is_visible_to_everyone_including_visitors(self):
        self.assertTrue(can_view({"team": "public"}, CAROL))
        self.assertTrue(can_view({"team": "public"}, ALICE))

    def test_all_team_needs_an_identity(self):
        self.assertTrue(can_view({"team": "all"}, BOB))
        self.assertFalse(can_view({"team": "all"}, CAROL))
        self.assertFalse(can_view({"team": "all"}, ANONYMOUS))

    def test_team_membership_still_applies(self):
        self.assertFalse(can_view({"team": "ops"}, BOB))
        self.assertTrue(can_view({"team": "ops"}, ALICE))

    def test_unregistered_doc_is_never_visible(self):
        self.assertFalse(can_view(None, DAVE))


class TwoLayerTest(unittest.TestCase):
    def test_first_layer_hides_other_teams_and_counts_them(self):
        hits, blocked = search(INDEX, "部署后 502 怎么排查", BOB)
        self.assertEqual(hits, [])
        self.assertEqual(blocked, 1)

    def test_union_of_teams_is_allowed(self):
        hits, blocked = search(INDEX, "灰度发布 监控", DAVE)
        self.assertEqual([h["doc_id"] for h in hits], ["runbook"])
        self.assertEqual(blocked, 0)

    def test_second_layer_drops_hit_when_copy_disagrees_with_acl(self):
        hits, _ = search(INDEX, "部署后 502 怎么排查", ALICE)
        tampered_acl = {"502": {"team": "sre", "owner": "alice"}}
        kept, dropped = verify_acl(hits, ALICE, tampered_acl)
        self.assertEqual(kept, [])
        self.assertEqual(dropped[0]["why"], "acl_deny")

    def test_second_layer_flags_mismatch_between_copy_and_truth(self):
        hits, _ = search(INDEX, "部署后 502 怎么排查", ALICE)
        # acl 说 502 属于 ops，索引副本被篡改成 all → 第一层放行，第二层拦下
        hits[0]["team"] = "all"
        kept, dropped = verify_acl(hits, ALICE, ACL)
        self.assertEqual(kept, [])
        self.assertEqual(dropped[0]["why"], "acl_mismatch")


class DenyVsRejectTest(unittest.TestCase):
    def test_no_permission_returns_deny_not_reject(self):
        def boom(_messages):
            raise AssertionError("不该调用模型")

        result = answer_question(INDEX, "部署后 502 怎么排查", boom, CAROL, ACL)
        self.assertEqual(result["status"], "deny")
        self.assertEqual(result["answer"], "无可见资料")
        self.assertEqual(result["citations"], [])
        self.assertGreaterEqual(result["acl_blocked"], 1)

    def test_deny_text_does_not_leak_titles_or_excerpts(self):
        result = answer_question(INDEX, "部署后 502 怎么排查", lambda _m: "", CAROL, ACL)
        blob = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("nginx", blob)
        self.assertNotIn("aaaaaaaaaa", blob)

    def test_no_hits_anywhere_still_rejects(self):
        result = answer_question(INDEX, "公司年会在哪办", lambda _m: "", ALICE, ACL)
        self.assertEqual(result["status"], "reject")
        self.assertEqual(result["answer"], "拒答")

    def test_authorized_user_still_gets_answer(self):
        result = answer_question(
            INDEX,
            "部署后 502 怎么排查",
            lambda _m: "先看 nginx 错误日志（502#aaaaaaaaaa）。",
            ALICE,
            ACL,
        )
        self.assertEqual(result["status"], "answer")
        self.assertEqual([c["chunk_id"] for c in result["citations"]], ["aaaaaaaaaa"])


class PublicVsAllTest(unittest.TestCase):
    def test_visitor_reads_public_doc(self):
        result = answer_question(
            INDEX, "本周值班怎么安排", lambda _m: "由基础设施组轮值（notice#cccccccccc）。", CAROL, ACL
        )
        self.assertEqual(result["status"], "answer")
        self.assertEqual([c["doc_id"] for c in result["citations"]], ["notice"])

    def test_visitor_cannot_read_all_team_doc(self):
        result = answer_question(INDEX, "权限按什么粒度授权", lambda _m: "不该调用", CAROL, ACL)
        self.assertEqual(result["status"], "deny")
        self.assertEqual(result["answer"], "无可见资料")

    def test_registered_user_reads_all_team_doc(self):
        result = answer_question(
            INDEX, "权限按什么粒度授权", lambda _m: "按团队授权（permissions#dddddddddd）。", BOB, ACL
        )
        self.assertEqual(result["status"], "answer")
        self.assertEqual([c["doc_id"] for c in result["citations"]], ["permissions"])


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
