"""把本地 Markdown 切成 chunk 并写入可重复执行的索引。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INDEX = ROOT / "index.json"
CHUNK_MAX_CHARS = 400
CHUNK_MIN_CHARS = 10
INDEX_VERSION = 1


class IngestError(Exception):
    """面向用户的入库错误。"""


def doc_id_for(path, root):
    """doc_id 只由相对路径决定，文档内容变化不会改变它。"""
    return str(path.relative_to(root).with_suffix("")).replace(os.sep, "/")


def split_chunks(text, max_chars=CHUNK_MAX_CHARS):
    """按标题边界和长度上限切分，chunk 保留原文行号。"""
    lines = text.splitlines()
    chunks = []
    buf = []
    start = None
    for lineno, line in enumerate(lines, 1):
        if start is None:
            start = lineno
        buf.append(line)
        next_is_heading = lineno < len(lines) and lines[lineno].startswith("#")
        if next_is_heading or len("\n".join(buf)) >= max_chars:
            _append_chunk(chunks, buf, start, max_chars)
            buf, start = [], None
    if buf:
        _append_chunk(chunks, buf, start, max_chars)
    return chunks


def _append_chunk(chunks, buf, start, max_chars):
    body = "\n".join(buf).strip()
    if len(body) < CHUNK_MIN_CHARS:
        return
    for piece in _split_by_length(body, max_chars):
        chunks.append(
            {
                "chunk_id": hashlib.sha1(piece.encode("utf-8")).hexdigest()[:10],
                "line_start": start,
                "line_end": start + len(buf) - 1,
                "text": piece,
            }
        )


def _split_by_length(text, max_chars):
    """单行超长时按长度硬切，优先在换行或句号处断开。"""
    if len(text) <= max_chars:
        return [text]
    pieces = []
    rest = text
    while rest:
        if len(rest) <= max_chars:
            pieces.append(rest)
            break
        cut = rest.rfind("\n", 0, max_chars)
        if cut < max_chars // 2:
            cut = rest.rfind("。", 0, max_chars)
        if cut < max_chars // 2:
            cut = max_chars
        pieces.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    return pieces


def build_doc(path, root):
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        raise IngestError("空文件")
    chunks = split_chunks(raw)
    if not chunks:
        raise IngestError("没有可索引的内容")
    return {
        "source": str(path.relative_to(root)).replace(os.sep, "/"),
        "lines": len(raw.splitlines()),
        "chunks": chunks,
    }


def load_index(path):
    if not path.exists():
        return {"version": INDEX_VERSION, "user": None, "docs": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise IngestError(f"索引文件损坏，请删除后重建：{path}") from None
    if data.get("version") != INDEX_VERSION:
        raise IngestError(f"索引版本不兼容，请删除后重建：{path}")
    return data


def write_index(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".index-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def run(root, user, index_path):
    if not root.is_dir():
        raise IngestError(f"目录不存在：{root}")
    md_files = sorted(p for p in root.rglob("*.md") if p.is_file())
    if not md_files:
        raise IngestError(f"目录下没有 .md 文件：{root}")

    index = load_index(index_path)
    stats = {"scanned": len(md_files), "changed": [], "added": 0, "removed": 0, "skipped": []}
    docs = dict(index["docs"])
    for path in md_files:
        doc_id = doc_id_for(path, root)
        try:
            doc = build_doc(path, root)
        except (IngestError, UnicodeDecodeError) as exc:
            reason = str(exc) if isinstance(exc, IngestError) else "不是 UTF-8 文本"
            stats["skipped"].append((str(path.relative_to(root)), reason))
            continue
        old = docs.get(doc_id)
        if old and _chunk_ids(old) == _chunk_ids(doc):
            continue
        old_ids, new_ids = set(_chunk_ids(old)), set(_chunk_ids(doc))
        stats["added"] += len(new_ids - old_ids)
        stats["removed"] += len(old_ids - new_ids)
        stats["changed"].append(doc_id)
        docs[doc_id] = doc

    if stats["changed"] or index["user"] != user:
        write_index(index_path, {"version": INDEX_VERSION, "user": user, "docs": docs})
    stats["total_chunks"] = sum(len(d["chunks"]) for d in docs.values())
    stats["index_path"] = index_path
    return stats


def _chunk_ids(doc):
    return [c["chunk_id"] for c in doc["chunks"]] if doc else []


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Markdown 目录，例如 docs/fixtures")
    parser.add_argument("--user", required=True, help="登记人，写入索引元数据")
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX, help="索引文件路径")
    args = parser.parse_args(argv)

    try:
        stats = run(args.root, args.user, args.index)
    except IngestError as exc:
        print(f"[入库] 失败：{exc}", file=sys.stderr)
        return 1

    print(f"[入库] 扫描 {stats['scanned']} 个 md 文件，user={args.user}")
    if stats["changed"]:
        print(
            f"[入库] 变更 {len(stats['changed'])} 篇："
            f"新增 {stats['added']} chunk，移除 {stats['removed']}，"
            f"总计 {stats['total_chunks']} chunk"
        )
    else:
        print(f"[入库] 无变更，总计 {stats['total_chunks']} chunk（重复执行不重复建索引）")
    for name, reason in stats["skipped"]:
        print(f"[入库] 跳过 {name}：{reason}")
    print(f"[入库] 索引：{stats['index_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
