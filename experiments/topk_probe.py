"""一次性实验：同一问题在不同 TOP_K 下，答案和引用长什么样。

不改 src/ask.py，只复用它的 retrieve / build_messages / split_citations。
用法：python3 -m experiments.topk_probe "问题" 1 3
"""

import json
import sys
from pathlib import Path

from src.ask import (DEFAULT_INDEX, build_messages, chat_completion, retrieve,
                     split_citations, strip_citation_marks)
from src.chat import load_config

ROOT = Path(__file__).resolve().parents[1]


def main(argv):
    question = argv[1]
    ks = [int(k) for k in argv[2:]] or [1]
    index = json.loads(DEFAULT_INDEX.read_text(encoding="utf-8"))
    config = load_config(ROOT / ".env")
    for k in ks:
        hits = retrieve(index, question, top_k=k)
        print(f"\n{'=' * 12} TOP_K={k}  命中 {len(hits)} 条 {'=' * 12}")
        for hit in hits:
            print(f"  进上下文: {hit['doc_id']}#{hit['chunk_id']}  score={hit['score']}  L{hit['line_start']}-{hit['line_end']}")
        if not hits:
            print("  [拒答] 检索零命中")
            continue
        raw = chat_completion(config, build_messages(question, hits))
        citations, invalid = split_citations(raw, hits)
        print(f"  [答案] {strip_citation_marks(raw)}")
        print(f"  [引用] {[f'{c['doc_id']}#{c['chunk_id']}' for c in citations]}")
        print(f"  [非法引用] {invalid}")


if __name__ == "__main__":
    main(sys.argv)
