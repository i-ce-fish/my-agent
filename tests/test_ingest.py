"""R1：入库、切分、引用行号与幂等。"""

import json
from pathlib import Path
import tempfile
import unittest

from src.ingest import IngestError, run, split_chunks


def write_acl(root, entries):
    return write(root, "acl.json", json.dumps(entries, ensure_ascii=False))


def write(root, name, text):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class SplitChunksTest(unittest.TestCase):
    def test_heading_starts_new_chunk(self):
        text = "# 标题\n\n正文一段。\n\n## 第二节\n\n正文二段。"
        chunks = split_chunks(text)
        self.assertEqual(len(chunks), 2)
        self.assertTrue(chunks[1]["text"].startswith("## 第二节"))

    def test_line_range_matches_source(self):
        text = "# 标题\n\n第一段内容比较长一些。\n\n## 第二节\n\n第二段内容也比较长。"
        lines = text.splitlines()
        for chunk in split_chunks(text):
            source = "\n".join(lines[chunk["line_start"] - 1 : chunk["line_end"]])
            self.assertEqual(source.strip(), chunk["text"])

    def test_long_section_is_capped(self):
        text = "# 标题\n\n" + "长" * 1000
        chunks = split_chunks(text, max_chars=100)
        self.assertGreater(len(chunks), 1)


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "docs"
        self.index = Path(self.tmp.name) / "index.json"
        write(self.root, "a.md", "# A\n\n这是 A 文档的第一段内容。\n\n## A2\n\n这是 A 文档的第二段内容。")
        write(self.root, "b.md", "# B\n\n这是 B 文档的内容，同样足够长。")
        write_acl(self.root, {"a": {"team": "ops", "owner": "alice"},
                              "b": {"team": "all", "owner": "alice"}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_run_builds_index(self):
        stats = run(self.root, "alice", self.index)
        data = json.loads(self.index.read_text(encoding="utf-8"))
        self.assertEqual(sorted(data["docs"]), ["a", "b"])
        self.assertEqual(data["user"], "alice")
        self.assertEqual(stats["added"], stats["total_chunks"])
        self.assertGreater(stats["total_chunks"], 2)

    def test_second_run_is_idempotent(self):
        run(self.root, "alice", self.index)
        before = self.index.read_bytes()
        stats = run(self.root, "alice", self.index)
        self.assertEqual(stats["changed"], [])
        self.assertEqual(stats["added"], 0)
        self.assertEqual(stats["removed"], 0)
        self.assertEqual(self.index.read_bytes(), before)

    def test_empty_file_is_skipped_and_index_unchanged(self):
        run(self.root, "alice", self.index)
        before = self.index.read_bytes()
        write(self.root, "empty.md", "   \n\n")
        stats = run(self.root, "alice", self.index)
        self.assertEqual(stats["changed"], [])
        self.assertEqual([name for name, _ in stats["skipped"]], ["empty.md"])
        self.assertEqual(self.index.read_bytes(), before)

    def test_non_markdown_is_ignored(self):
        write(self.root, "note.txt", "# 不是 markdown 目录里的文件\n\n内容足够长。")
        stats = run(self.root, "alice", self.index)
        self.assertEqual(stats["scanned"], 2)
        self.assertNotIn("note", json.loads(self.index.read_text(encoding="utf-8"))["docs"])

    def test_editing_one_doc_only_rebuilds_that_doc(self):
        run(self.root, "alice", self.index)
        data = json.loads(self.index.read_text(encoding="utf-8"))
        old_a = [c["chunk_id"] for c in data["docs"]["a"]["chunks"]]
        old_b = [c["chunk_id"] for c in data["docs"]["b"]["chunks"]]

        write(self.root, "a.md", "# A\n\n这是 A 文档改过之后的内容。")
        stats = run(self.root, "alice", self.index)

        data = json.loads(self.index.read_text(encoding="utf-8"))
        new_a = [c["chunk_id"] for c in data["docs"]["a"]["chunks"]]
        self.assertEqual(stats["changed"], ["a"])
        self.assertEqual([c["chunk_id"] for c in data["docs"]["b"]["chunks"]], old_b)
        self.assertEqual(stats["removed"], len(set(old_a) - set(new_a)))
        self.assertEqual(stats["added"], len(set(new_a) - set(old_a)))

    def test_missing_dir_raises(self):
        with self.assertRaises(IngestError):
            run(Path(self.tmp.name) / "nope", "alice", self.index)

    def test_document_without_acl_is_skipped(self):
        write(self.root, "c.md", "# C\n\n这篇没有登记 ACL 的文档。")
        stats = run(self.root, "alice", self.index)
        self.assertIn(("c.md", "acl.json 未登记，跳过（team 未知）"), stats["skipped"])
        docs = json.loads(self.index.read_text(encoding="utf-8"))["docs"]
        self.assertNotIn("c", docs)

    def test_removing_acl_entry_prunes_doc_from_index(self):
        run(self.root, "alice", self.index)
        write_acl(self.root, {"a": {"team": "ops", "owner": "alice"}})
        stats = run(self.root, "alice", self.index, )
        self.assertEqual(stats["pruned"], ["b"])
        docs = json.loads(self.index.read_text(encoding="utf-8"))["docs"]
        self.assertEqual(sorted(docs), ["a"])

    def test_acl_only_change_rewrites_chunk_meta_without_changing_ids(self):
        run(self.root, "alice", self.index)
        before = json.loads(self.index.read_text(encoding="utf-8"))
        old_ids = [c["chunk_id"] for c in before["docs"]["a"]["chunks"]]
        write_acl(self.root, {"a": {"team": "sre", "owner": "alice"},
                              "b": {"team": "all", "owner": "alice"}})
        stats = run(self.root, "alice", self.index)
        after = json.loads(self.index.read_text(encoding="utf-8"))
        self.assertEqual(stats["acl_rewritten"], 1)
        self.assertEqual(stats["changed"], [])
        self.assertEqual([c["chunk_id"] for c in after["docs"]["a"]["chunks"]], old_ids)
        self.assertEqual({c["team"] for c in after["docs"]["a"]["chunks"]}, {"sre"})

    def test_user_change_updates_meta_without_rebuilding(self):
        run(self.root, "alice", self.index)
        stats = run(self.root, "bob", self.index)
        data = json.loads(self.index.read_text(encoding="utf-8"))
        self.assertEqual(stats["changed"], [])
        self.assertEqual(data["user"], "bob")


if __name__ == "__main__":
    unittest.main()
