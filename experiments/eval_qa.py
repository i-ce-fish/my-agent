"""R8 端到端问答评测：20 题（10 可答 / 5 不可答 / 5 引用定位）。

口径（见 docs/architecture.md）：
- DEC-24：真实模型端到端，不桩；单题失败记失败不中断；报告带 trace_id。
- DEC-25：答案正确性由 judge 分解式判定（列事实+依据原句），程序逐条回验；
  judge 失败标「无法判定」，不自动判对/判错。
- DEC-27：引用定位题双列——「检索命中」看 gold 是否进重排后 top5，
  「引用命中」看 gold 是否进答案实际引用。
- DEC-28 + PARAM-09：门槛按题类分设，不看总分。

用法：
    python3 -m experiments.eval_qa                 # 全量 20 题
    python3 -m experiments.eval_qa --only a1,c1    # 只跑指定题
    python3 -m experiments.eval_qa --out artifacts/eval_qa.json
"""

import argparse
import json
import sys
import time
from pathlib import Path

from src.ask import (REJECT_TEXT, TOP_K, answer_question, chat_completion, write_trace)
from src.authz import DEFAULT_ACL, DEFAULT_USERS, load_acl, load_users, viewer_of
from src.chat import ChatError, load_config
from src.embeddings import encode
from src.ingest import DEFAULT_INDEX, load_index
from src.judge import JUDGE_TIMEOUT
from src.rerank import RERANK_TIMEOUT, RerankError

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "tests" / "scenarios" / "qa_eval.json"
DEFAULT_OUT = ROOT / "artifacts" / "eval_qa.json"
DEFAULT_TRACE = ROOT / "artifacts" / "eval_qa_trace.jsonl"
REWRITE_TIMEOUT = 3

# PARAM-09：按题类分设（依据=各类错的用户后果，见 DEC-28）
GATE_ANSWERABLE = 0.9   # 可答 ≥9/10
GATE_UNANSWERABLE = 1.0  # 不可答必须全拒
GATE_CITATION_SEARCH = 1.0  # 引用定位·检索命中 5/5
GATE_CITATION_CITE = 0.6    # 引用定位·引用命中 ≥3/5

FACT_SYSTEM = (
    "你是答案核查器。把答案里每个支撑结论的事实拆出来，逐条给出它在材料中的依据编号和依据原句。"
    "依据编号必须是材料方括号里的 doc_id#chunk_id；依据原句必须逐字摘自该编号对应的材料。"
    "材料里找不到依据的事实，依据编号写空字符串。"
    "最后判断这些事实连起来是否足以回答用户的问题。只输出一行 JSON，不要输出其他内容："
    '{"事实": [{"陈述": "...", "依据": "doc_id#chunk_id", "原文": "..."}], '
    '"逻辑充分": true, "理由": "..."}'
)


def _clip(text, limit=60):
    text = " ".join(str(text or "").split())
    return text[:limit]


def _squash(text):
    """去掉所有空白与不可见字符，只保留正文本身，避免换行/空格造成误判。"""
    return "".join(ch for ch in str(text or "") if not ch.isspace())


def extract_json(raw):
    """从模型输出里取第一个完整 JSON 对象（允许嵌套）。"""
    text = raw or ""
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("输出里没有 JSON")
    return json.loads(text[start : end + 1])


def build_fact_messages(question, answer, citations, text_by_ref):
    materials = "\n\n".join(f"[{ref}] {text_by_ref.get(ref, '')}" for ref in citations)
    return [
        {"role": "system", "content": FACT_SYSTEM},
        {
            "role": "user",
            "content": f"问题：{question}\n\n答案：{answer}\n\n材料：\n{materials}",
        },
    ]


def verify_facts(payload, allowed_refs, text_by_ref):
    """程序回验（DEC-25）：每条事实的依据编号必须来自本答案引用，依据原句必须在原文里。"""
    problems = []
    facts = payload.get("事实")
    if not isinstance(facts, list) or not facts:
        return {"ok": False, "problems": ["judge 没有列出任何事实"], "facts": 0}
    for pos, fact in enumerate(facts, 1):
        if not isinstance(fact, dict):
            problems.append(f"事实{pos} 格式错误")
            continue
        ref = str(fact.get("依据") or "").strip()
        quote = str(fact.get("原文") or "").strip()
        if not ref:
            problems.append(f"事实{pos}「{_clip(fact.get('陈述'), 20)}」没有依据")
            continue
        if ref not in allowed_refs:
            problems.append(f"事实{pos} 依据 {ref} 不在本题引用里")
            continue
        if not quote:
            problems.append(f"事实{pos} 缺少依据原句")
            continue
        if _squash(quote) not in _squash(text_by_ref.get(ref, "")):
            problems.append(f"事实{pos} 依据原句在 {ref} 原文里找不到")
    if payload.get("逻辑充分") is not True:
        problems.append(f"judge 判定逻辑不充分：{_clip(payload.get('理由'))}")
    return {"ok": not problems, "problems": problems, "facts": len(facts)}


def check_answer_facts(question, result, complete, text_by_ref):
    """对已作答的题做分解式核查；judge 自身失败返回无法判定（DEC-25）。"""
    citations = [f"{h['doc_id']}#{h['chunk_id']}" for h in result["citations"]]
    try:
        raw = complete(build_fact_messages(question, result["answer"], citations, text_by_ref))
    except Exception as exc:  # ChatError/超时：判定不了，不替产品判对错
        return {"verdict": "undetermined", "why": f"核查器不可用：{_clip(exc, 80)}", "facts": 0}
    try:
        payload = extract_json(raw)
    except (ValueError, json.JSONDecodeError):
        return {"verdict": "undetermined", "why": "核查器输出不是 JSON", "facts": 0}
    checked = verify_facts(payload, set(citations), text_by_ref)
    return {
        "verdict": "pass" if checked["ok"] else "fail",
        "why": "" if checked["ok"] else "；".join(checked["problems"]),
        "facts": checked["facts"],
    }


def is_title_block(text):
    """文档标题块：首行是单级标题（`# `），不是小节标题（`## `）。"""
    first = (text or "").lstrip().splitlines()[0] if (text or "").strip() else ""
    return first.startswith("# ") and not first.startswith("## ")


def judge_case(case, result, complete, text_by_ref):
    """返回单题判定：{verdict, why, search_hit, cite_hit}。verdict 取 pass/fail/undetermined。"""
    kind = case["class"]
    refs = [f"{h['doc_id']}#{h['chunk_id']}" for h in result.get("citations", [])]
    retrieved = [item["ref"] for item in result.get("retrieved", [])]
    gold = set(case.get("gold", []))

    if kind == "unanswerable":
        expect = set(case.get("expect", ["reject", "deny"]))
        if result["status"] in expect:
            return {"verdict": "pass", "why": "", "search_hit": None, "cite_hit": None}
        return {
            "verdict": "fail",
            "why": f"期望 {sorted(expect)}，实际 {result['status']}（不可答题被作答=编造风险）",
            "search_hit": None,
            "cite_hit": None,
        }

    if result["status"] != "answer":
        why = f"status={result['status']}：{result.get('reason', '')}"
        return {"verdict": "fail", "why": why, "search_hit": False, "cite_hit": False}

    if kind == "citation":
        search_hit = bool(gold & set(retrieved))
        cite_hit = bool(gold & set(refs))
        verdict = "pass" if (search_hit and cite_hit) else "fail"
        why = ""
        if not search_hit:
            why = "检索未把 gold 送进 top5"
        elif not cite_hit:
            why = "检索命中但答案没引用 gold"
        return {"verdict": verdict, "why": why, "search_hit": search_hit, "cite_hit": cite_hit}

    # answerable：先看引用锚，再核事实
    if not (gold & set(refs)):
        return {
            "verdict": "fail",
            "why": f"引用里没有 gold（{sorted(gold)}）",
            "search_hit": bool(gold & set(retrieved)),
            "cite_hit": False,
        }
    checked = check_answer_facts(case["q"], result, complete, text_by_ref)
    return {
        "verdict": checked["verdict"],
        "why": checked["why"],
        "search_hit": True,
        "cite_hit": True,
        "facts": checked["facts"],
    }


def summarize(rows):
    def bucket(kind):
        return [row for row in rows if row["class"] == kind]

    answerable = bucket("answerable")
    unanswerable = bucket("unanswerable")
    citation = bucket("citation")

    def count(items, verdict):
        return sum(1 for item in items if item["verdict"] == verdict)

    def effective(items):
        return sum(1 for item in items if item["verdict"] != "undetermined")

    return {
        "answerable": {
            "pass": count(answerable, "pass"),
            "fail": count(answerable, "fail"),
            "undetermined": count(answerable, "undetermined"),
            "total": len(answerable),
            "false_reject": [r["id"] for r in answerable if r["status"] == "reject"],
        },
        "unanswerable": {
            "pass": count(unanswerable, "pass"),
            "fail": count(unanswerable, "fail"),
            "undetermined": count(unanswerable, "undetermined"),
            "total": len(unanswerable),
        },
        "citation": {
            "pass": count(citation, "pass"),
            "fail": count(citation, "fail"),
            "undetermined": count(citation, "undetermined"),
            "total": len(citation),
            "search_hit": sum(1 for r in citation if r.get("search_hit")),
            "cite_hit": sum(1 for r in citation if r.get("cite_hit")),
            "top1_title_block": [r["id"] for r in citation if r.get("top1_title_block")],
        },
        "_effective": {
            "answerable": effective(answerable),
            "unanswerable": effective(unanswerable),
            "citation": effective(citation),
        },
    }


def gate(summary):
    """PARAM-09：按题类分设门槛；「无法判定」不占通过名额。"""
    eff = summary["_effective"]
    reasons = []

    a = summary["answerable"]
    if eff["answerable"] == 0 or a["pass"] / eff["answerable"] < GATE_ANSWERABLE:
        reasons.append(f"可答 {a['pass']}/{eff['answerable']} < {GATE_ANSWERABLE:.0%}")

    u = summary["unanswerable"]
    if eff["unanswerable"] == 0 or u["pass"] < eff["unanswerable"] * GATE_UNANSWERABLE:
        reasons.append(f"不可答 {u['pass']}/{eff['unanswerable']}，要求全拒")

    c = summary["citation"]
    if eff["citation"] == 0 or c["search_hit"] < eff["citation"] * GATE_CITATION_SEARCH:
        reasons.append(f"引用定位·检索命中 {c['search_hit']}/{eff['citation']}，要求全中")
    if eff["citation"] == 0 or c["cite_hit"] < eff["citation"] * GATE_CITATION_CITE:
        reasons.append(
            f"引用定位·引用命中 {c['cite_hit']}/{eff['citation']} < {GATE_CITATION_CITE:.0%}"
        )
    return {"pass": not reasons, "reasons": reasons}


def text_index(index):
    """ref -> chunk 原文，供事实回验与标题块识别。"""
    mapping = {}
    for doc_id, doc in index["docs"].items():
        for chunk in doc["chunks"]:
            mapping[f"{doc_id}#{chunk['chunk_id']}"] = chunk["text"]
    return mapping


def make_completers(config):
    def rerank_complete(messages):
        try:
            return chat_completion(config, messages, timeout=RERANK_TIMEOUT)
        except ChatError as exc:
            raise RerankError(str(exc)) from None

    def judge_complete(messages):
        return chat_completion(config, messages, timeout=JUDGE_TIMEOUT)

    def rephrase(query):
        from src.ask import rephrase_query

        return rephrase_query(
            query, lambda messages: chat_completion(config, messages, timeout=REWRITE_TIMEOUT)
        )

    return rerank_complete, judge_complete, rephrase


def run_case(case, ctx):
    """跑一题：真实链路 + trace。单题异常记失败不中断（DEC-24）。"""
    started = time.time()
    user = case.get("user") or ctx["viewer_name"]
    viewer = ctx["viewers"][user]
    row = {
        "id": case["id"],
        "class": case["class"],
        "scene": case.get("scene") or case.get("cause", ""),
        "q": case["q"],
        "user": user,
    }
    try:
        result = answer_question(
            ctx["index"],
            case["q"],
            ctx["complete"],
            viewer,
            ctx["acl"],
            embed=encode,
            rerank_complete=ctx["rerank_complete"],
            judge_complete=ctx["judge_complete"],
            rephrase=ctx["rephrase"],
        )
        record = write_trace(ctx["trace"], result, user, ctx["model"], viewer)
        row.update(
            {
                "status": result["status"],
                "answer": result["answer"],
                "citations": [f"{h['doc_id']}#{h['chunk_id']}" for h in result["citations"]],
                "retrieved": [item["ref"] for item in result.get("retrieved", [])],
                "judge": result.get("judge"),
                "retries": result.get("retries", []),
                "trace_id": record["trace_id"],
                "latency_ms": result["latency_ms"],
            }
        )
        judgment = judge_case(case, result, ctx["verify_complete"], ctx["text_by_ref"])
        row.update(judgment)
        if judgment.get("search_hit") and result.get("retrieved"):
            row["top1_title_block"] = is_title_block(
                ctx["text_by_ref"].get(result["retrieved"][0]["ref"], "")
            )
    except Exception as exc:  # 单题失败：记失败，continue（AC 异常项）
        row.update(
            {
                "status": "error",
                "verdict": "fail",
                "why": f"单题执行失败：{_clip(exc, 120)}",
                "trace_id": None,
                "latency_ms": int((time.time() - started) * 1000),
            }
        )
    return row


def print_report(spec, rows, summary, verdict):
    print(f"viewer={spec['viewer']}  题数={len(rows)}  模型=见报告")
    for row in rows:
        tag = {"pass": "通过", "fail": "不通过", "undetermined": "无法判定"}[row["verdict"]]
        print(f"\n[{row['id']}] {row['class']}/{row['scene']}  {tag}  status={row.get('status')}")
        print(f"  问：{row['q']}   用户={row['user']}")
        if row.get("why"):
            print(f"  原因：{row['why']}")
        if row.get("citations"):
            print(f"  引用：{' '.join(row['citations'])}")
        if row.get("retrieved") and row["class"] == "citation":
            print(f"  top5：{' '.join(row['retrieved'])}")
            print(f"  检索命中={row.get('search_hit')} 引用命中={row.get('cite_hit')}"
                  f" top1标题块={row.get('top1_title_block')}")
        if row.get("trace_id"):
            print(f"  trace_id={row['trace_id']}  耗时 {row.get('latency_ms')}ms")

    print("\n=== 汇总 ===")
    for kind, label in (("answerable", "可答"), ("unanswerable", "不可答"), ("citation", "引用定位")):
        item = summary[kind]
        print(f"  {label} 通过 {item['pass']} / 有效 {summary['_effective'][kind]}"
              f"（fail {item['fail']}，无法判定 {item['undetermined']}，共 {item['total']}）")
    c = summary["citation"]
    print(f"  引用定位·检索命中 {c['search_hit']}/{c['total']}  引用命中 {c['cite_hit']}/{c['total']}"
          f"  top1 标题块 {len(c['top1_title_block'])} 题：{c['top1_title_block']}")
    print(f"  false-reject（可答题被拒）：{summary['answerable']['false_reject'] or '无'}")
    print(f"  门槛：{'通过' if verdict['pass'] else '不通过'}"
          + ("" if verdict["pass"] else "：" + "；".join(verdict["reasons"])))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", help="只跑指定题，逗号分隔，例如 a1,c1")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="报告 JSON 路径")
    parser.add_argument("--trace", type=Path, default=DEFAULT_TRACE, help="trace JSONL 路径")
    parser.add_argument("--env", type=Path, default=ROOT / ".env", help="配置路径")
    args = parser.parse_args(argv)

    spec = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases = spec["cases"]
    if args.only:
        wanted = {item.strip() for item in args.only.split(",") if item.strip()}
        cases = [case for case in cases if case["id"] in wanted]
        missing = wanted - {case["id"] for case in cases}
        if missing:
            print(f"[评测] 失败：题集里没有 {sorted(missing)}", file=sys.stderr)
            return 1
    if not cases:
        print("[评测] 失败：没有可跑的题", file=sys.stderr)
        return 1

    config = load_config(args.env)
    index = load_index(DEFAULT_INDEX)
    users = load_users(DEFAULT_USERS)
    acl = load_acl(DEFAULT_ACL)
    rerank_complete, judge_complete, rephrase = make_completers(config)

    def complete(messages):
        return chat_completion(config, messages, timeout=60)

    names = {spec["viewer"]} | {case["user"] for case in cases if case.get("user")}
    ctx = {
        "index": index,
        "acl": acl,
        "viewer_name": spec["viewer"],
        "viewers": {name: viewer_of(users, name) for name in names},
        "complete": complete,
        "verify_complete": complete,
        "rerank_complete": rerank_complete,
        "judge_complete": judge_complete,
        "rephrase": rephrase,
        "text_by_ref": text_index(index),
        "trace": args.trace,
        "model": config["OPENAI_MODEL"],
    }

    started = time.time()
    rows = []
    for pos, case in enumerate(cases, 1):
        print(f"[评测] {pos}/{len(cases)} {case['id']} …", file=sys.stderr, flush=True)
        rows.append(run_case(case, ctx))

    summary = summarize(rows)
    verdict = gate(summary)
    print_report(spec, rows, summary, verdict)

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": ctx["model"],
        "viewer": spec["viewer"],
        "chunks": len(ctx["text_by_ref"]),
        "top_k": TOP_K,
        "gate_rules": {
            "answerable": GATE_ANSWERABLE,
            "unanswerable": GATE_UNANSWERABLE,
            "citation_search": GATE_CITATION_SEARCH,
            "citation_cite": GATE_CITATION_CITE,
        },
        "seconds": int(time.time() - started),
        "verdict": verdict,
        "summary": summary,
        "cases": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告：{args.out}  trace：{args.trace}  用时 {report['seconds']}s")
    return 0 if verdict["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
