"""把本地 Markdown 切成 chunk 并写入可重复执行的索引。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

from src.authz import AuthzError, acl_fingerprint, load_acl
from src.embeddings import DIM, MODEL_NAME, EmbedError, encode


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INDEX = ROOT / "index.json"
CHUNK_MAX_CHARS = 400
CHUNK_MIN_CHARS = 10
INDEX_VERSION = 2
ACL_NAME = "acl.json"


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


def run(root, user, index_path, acl_path=None):
    if not root.is_dir():
        raise IngestError(f"目录不存在：{root}")
    acl_path = Path(acl_path) if acl_path else root / ACL_NAME
    try:
        acl = load_acl(acl_path)
    except AuthzError as exc:
        raise IngestError(str(exc)) from None
    fingerprint = acl_fingerprint(acl_path)

    md_files = sorted(p for p in root.rglob("*.md") if p.is_file())
    if not md_files:
        raise IngestError(f"目录下没有 .md 文件：{root}")

    index = load_index(index_path)
    stats = {
        "scanned": len(md_files),
        "changed": [],
        "added": 0,
        "removed": 0,
        "skipped": [],
        "acl_rewritten": 0,
        "embedded": 0,
        "embed_degraded": "",
        "old_embed": index.get("embed"),
    }
    # 每次都由「文档树 + acl.json」重新生成：已删除的文档、被删掉 ACL 条目的文档
    # 都不会留在索引里，避免旧 team 副本残留造成越权。
    docs = {}
    for path in md_files:
        doc_id = doc_id_for(path, root)
        entry = acl.get(doc_id)
        if entry is None:
            stats["skipped"].append(
                (str(path.relative_to(root)), f"acl.json 未登记，跳过（team 未知）")
            )
            continue
        try:
            doc = build_doc(path, root)
        except (IngestError, UnicodeDecodeError) as exc:
            reason = str(exc) if isinstance(exc, IngestError) else "不是 UTF-8 文本"
            stats["skipped"].append((str(path.relative_to(root)), reason))
            continue
        for chunk in doc["chunks"]:
            chunk["team"] = entry["team"]
            chunk["owner"] = entry["owner"]
        old = index["docs"].get(doc_id)
        old_ids, new_ids = set(_chunk_ids(old)), set(_chunk_ids(doc))
        stats["added"] += len(new_ids - old_ids)
        stats["removed"] += len(old_ids - new_ids)
        if old and _chunk_ids(old) == _chunk_ids(doc):
            if _acl_of(old) != (entry["team"], entry["owner"]):
                stats["acl_rewritten"] += 1
        else:
            stats["changed"].append(doc_id)
        docs[doc_id] = doc

    stats["embedded"] = _attach_vectors(docs, index["docs"], stats)

    gone = set(index["docs"]) - set(docs)
    if gone:
        stats["removed"] += sum(len(index["docs"][d]["chunks"]) for d in gone)
        stats["pruned"] = sorted(gone)
    else:
        stats["pruned"] = []

    acl_drift = index.get("acl_fingerprint") not in (None, fingerprint)
    embed_meta = None if stats["embed_degraded"] else {"model": MODEL_NAME, "dim": DIM}
    if (
        stats["changed"]
        or gone
        or acl_drift
        or index["user"] != user
        or stats["embedded"]
        or index.get("embed") != embed_meta
    ):
        write_index(
            index_path,
            {
                "version": INDEX_VERSION,
                "user": user,
                "acl_fingerprint": fingerprint,
                "embed": embed_meta,
                "docs": docs,
            },
        )
    stats["total_chunks"] = sum(len(d["chunks"]) for d in docs.values())
    stats["index_path"] = index_path
    stats["acl_path"] = acl_path
    return stats


def _attach_vectors(docs, old_docs, stats):
    """向量随索引存储；chunk 内容没变就复用旧向量，模型换了则全部重算。"""
    old_model = (stats.get("old_embed") or {}).get("model")
    reuse = old_model in (None, MODEL_NAME)
    pending = []
    for doc_id, doc in docs.items():
        old = {c["chunk_id"]: c for c in (old_docs.get(doc_id) or {}).get("chunks", [])}
        for chunk in doc["chunks"]:
            old_hit = old.get(chunk["chunk_id"])
            if reuse and old_hit and old_hit.get("vector") and len(old_hit["vector"]) == DIM:
                chunk["vector"] = old_hit["vector"]
            else:
                pending.append((chunk, doc_id))
    if not pending:
        return 0
    try:
        vectors = encode([chunk["text"] for chunk, _ in pending])
    except EmbedError as exc:
        stats["embed_degraded"] = str(exc)[:80]
        return 0
    for (chunk, _), vector in zip(pending, vectors):
        chunk["vector"] = vector
    return len(pending)


def _chunk_ids(doc):
    return [c["chunk_id"] for c in doc["chunks"]] if doc else []


def _acl_of(doc):
    """同一文档内所有 chunk 的 (team, owner)；空文档返回空元组。"""
    if not doc or not doc["chunks"]:
        return ()
    first = doc["chunks"][0]
    return (first.get("team"), first.get("owner"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Markdown 目录，例如 docs/fixtures")
    parser.add_argument("--user", required=True, help="登记人，写入索引元数据")
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX, help="索引文件路径")
    parser.add_argument("--acl", type=Path, default=None, help="权限表，默认 <root>/acl.json")
    args = parser.parse_args(argv)

    try:
        stats = run(args.root, args.user, args.index, args.acl)
    except IngestError as exc:
        print(f"[入库] 失败：{exc}", file=sys.stderr)
        return 1

    print(f"[入库] 扫描 {stats['scanned']} 个 md 文件，user={args.user}")
    if stats["pruned"]:
        print(f"[入库] 移出索引 {len(stats['pruned'])} 篇：{', '.join(stats['pruned'])}（文档或 ACL 条目已删除）")
    if stats["acl_rewritten"]:
        print(f"[入库] 权限表变更：重写 {stats['acl_rewritten']} 篇的 chunk 元数据（chunk_id 不变）")
    if stats["changed"]:
        print(
            f"[入库] 变更 {len(stats['changed'])} 篇："
            f"新增 {stats['added']} chunk，移除 {stats['removed']}，"
            f"总计 {stats['total_chunks']} chunk"
        )
    elif not stats["pruned"] and not stats["acl_rewritten"]:
        print(f"[入库] 无变更，总计 {stats['total_chunks']} chunk（重复执行不重复建索引）")
    if stats["embed_degraded"]:
        print(f"[入库] 向量降级（embed_degraded）：{stats['embed_degraded']}；检索将只用词法")
    elif stats["embedded"]:
        print(f"[入库] 计算 {stats['embedded']} 个 chunk 的向量（{MODEL_NAME}）")
    for name, reason in stats["skipped"]:
        print(f"[入库] 跳过 {name}：{reason}")
    print(f"[入库] 索引：{stats['index_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
