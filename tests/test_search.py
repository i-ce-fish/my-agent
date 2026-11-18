"""R4 检索管线单测：融合、权限、降级、重排解析。"""

import unittest

from src.authz import Viewer
from src.embeddings import EmbedError
from src.rerank import RerankError, parse_order, rerank
from src.retrieval import ensure_vectors, fuse, retrieve, visible_chunks
from src.search import search

ALICE = Viewer(user="alice", teams=frozenset({"ops"}), known=True)
BOB = Viewer(user="bob", teams=frozenset({"all"}), known=True)


def chunk(chunk_id, text, team, vector=None):
    data = {
        "chunk_id": chunk_id,
        "line_start": 1,
        "line_end": 2,
        "text": text,
        "team": team,
        "owner": "alice",
    }
    if vector is not None:
        data["vector"] = vector
    return data


INDEX = {
    "version": 2,
    "user": "alice",
    "docs": {
        "runbook": {
            "source": "runbook.md",
            "chunks": [
                chunk("aaaaaaaaaa", "灰度发布 放多少流量", "ops", [1.0, 0.0]),
                chunk("bbbbbbbbbb", "回滚 触发条件", "ops", [0.6, 0.8]),
            ],
        },
        "notice": {
            "source": "notice.md",
            "chunks": [chunk("cccccccccc", "停机窗口 凌晨两点", "public", [0.0, 1.0])],
        },
        "permissions": {
            "source": "permissions.md",
            "chunks": [chunk("eeeeeeeeee", "权限按团队授权", "all", [0.2, 0.2])],
        },
        "secret": {
            "source": "secret.md",
            "chunks": [chunk("dddddddddd", "灰度发布 内部口令", "sre", [1.0, 0.0])],
        },
    },
}


def fake_embed(texts):
    """把查询映射成固定向量：含「流量」→ 偏第一维，含「停机」→ 偏第二维。"""
    vectors = []
    for text in texts:
        if "停机" in text or "窗口" in text:
            vectors.append([0.0, 1.0])
        elif "流量" in text or "灰度" in text:
            vectors.append([1.0, 0.0])
        else:
            vectors.append([0.5, 0.5])
    return vectors


class FuseTest(unittest.TestCase):
    def test_rrf_prefers_item_ranked_by_both(self):
        merged = fuse(
            [{"doc_id": "runbook", "chunk_id": "aaaaaaaaaa"}, {"doc_id": "notice", "chunk_id": "cccccccccc"}],
            [{"doc_id": "runbook", "chunk_id": "aaaaaaaaaa"}, {"doc_id": "notice", "chunk_id": "cccccccccc"}],
        )
        self.assertEqual(merged[0]["chunk_id"], "aaaaaaaaaa")
        self.assertEqual(merged[0]["ranks"], {"lexical": 1, "vector": 1})

    def test_rrf_ignores_score_scale(self):
        lex = [{"doc_id": "runbook", "chunk_id": "aaaaaaaaaa", "score": 1000}]
        vec = [{"doc_id": "notice", "chunk_id": "cccccccccc", "score": 0.01}]
        merged = fuse(lex, vec)
        self.assertEqual(len(merged), 2)
        self.assertAlmostEqual(merged[0]["rrf_score"], merged[1]["rrf_score"])

    def test_limit_truncates(self):
        merged = fuse(
            [{"doc_id": "a", "chunk_id": "0" * 10}],
            [{"doc_id": "b", "chunk_id": "1" * 10}],
            limit=1,
        )
        self.assertEqual(len(merged), 1)


class PermissionTest(unittest.TestCase):
    def test_visible_chunks_filters_by_team(self):
        refs = {c["doc_id"] for c in visible_chunks(INDEX, ALICE)}
        self.assertEqual(refs, {"runbook", "notice", "permissions"})

    def test_bob_sees_all_team_documents(self):
        # bob 只有 all 团队：public 与 all 可见，sre 的 secret 不可见
        refs = {c["doc_id"] for c in visible_chunks(INDEX, BOB)}
        self.assertEqual(refs, {"notice", "permissions"})


class DegradeTest(unittest.TestCase):
    def test_retrieve_reports_embed_degraded_and_keeps_lexical(self):
        index = {**INDEX, "docs": {k: {**v, "chunks": [dict(c, vector=None) for c in v["chunks"]]}
                                 for k, v in INDEX["docs"].items()}}

        def broken(texts):
            raise EmbedError("模型缺失")

        hits, meta = retrieve(index, "灰度发布 放多少流量", ALICE, embed=broken)
        self.assertTrue(meta["embed_degraded"])
        self.assertEqual(meta["channels"]["vector_count"], 0)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["chunk_id"], "aaaaaaaaaa")

    def test_ensure_vectors_reports_cold_when_missing(self):
        chunks = visible_chunks({**INDEX, "docs": {"runbook": {"source": "runbook.md", "chunks": [
            chunk("aaaaaaaaaa", "灰度发布", "ops")]}}}, ALICE)
        chunks, cold, degraded = ensure_vectors(chunks, embed=fake_embed)
        self.assertTrue(cold)
        self.assertFalse(degraded)
        self.assertEqual(len(chunks[0]["vector"]), 2)


class RerankTest(unittest.TestCase):
    hits = [
        {"doc_id": "runbook", "chunk_id": "aaaaaaaaaa", "text": "灰度发布"},
        {"doc_id": "runbook", "chunk_id": "bbbbbbbbbb", "text": "回滚"},
        {"doc_id": "notice", "chunk_id": "cccccccccc", "text": "停机"},
    ]

    def test_parse_order_drops_unknown_and_appends_missing(self):
        order = parse_order("notice#cccccccccc\nrunbook#bbbbbbbbbb\nzzz#ffffffffff", self.hits)
        self.assertEqual(order, ["notice#cccccccccc", "runbook#bbbbbbbbbb", "runbook#aaaaaaaaaa"])

    def test_parse_order_returns_empty_when_no_known_ref(self):
        self.assertEqual(parse_order("我无法判断", self.hits), [])

    def test_rerank_degrades_on_error(self):
        def boom(messages):
            raise RerankError("超时")

        out, info = rerank("问题", self.hits, boom)
        self.assertEqual([h["chunk_id"] for h in out], ["aaaaaaaaaa", "bbbbbbbbbb", "cccccccccc"])
        self.assertTrue(info["degraded"])
        self.assertFalse(info["applied"])

    def test_rerank_applies_model_order(self):
        out, info = rerank("问题", self.hits, lambda messages: "notice#cccccccccc")
        self.assertTrue(info["applied"])
        self.assertEqual(out[0]["chunk_id"], "cccccccccc")
        self.assertEqual(len(out), 3)


class SearchTest(unittest.TestCase):
    def test_search_fuses_and_limits(self):
        hits, meta = search(INDEX, "灰度发布 放多少流量", ALICE, top_k=2)
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0]["chunk_id"], "aaaaaaaaaa")
        self.assertEqual(meta["fusion"]["rrf_k"], 60)
        self.assertFalse(meta["rerank"]["applied"])

    def test_search_does_not_leak_unauthorized_document(self):
        hits, _ = search(INDEX, "灰度发布 内部口令", ALICE, top_k=5)
        self.assertNotIn("secret", {h["doc_id"] for h in hits})

    def test_search_rerank_disabled_when_complete_missing(self):
        hits, meta = search(INDEX, "回滚", ALICE, top_k=1, complete=None)
        self.assertEqual(meta["rerank"]["why"], "未启用")
        self.assertEqual(len(hits), 1)


if __name__ == "__main__":
    unittest.main()
