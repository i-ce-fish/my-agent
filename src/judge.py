"""相关性评估：检索之后、回答之前的一次独立模型调用（DEC-15 / DEC-18）。

口径：
- 模型对「问题 ↔ top5 材料」按相关性/覆盖性/充分性各打 1-5 分，分数只进 trace 做诊断；
- 判断条件只认「足够/不足」的判定，代码里不设数值分数线；
- 调用失败一律放行（judge_degraded=true），降级不制造新的拒答（DEC-15）。
"""

import json
import re

JUDGE_TIMEOUT = 8  # 与重排同级：这是回答前的最后一块模型依赖

VERDICT_SUFFICIENT = "足够"
VERDICT_INSUFFICIENT = "不足"

JUDGE_SYSTEM = (
    "你是检索结果评估器。判断给定材料是否足以回答用户的问题。"
    "只输出一行 JSON，格式："
    '{"相关性": <1-5 整数>, "覆盖性": <1-5 整数>, "充分性": <1-5 整数>, "判定": "足够" 或 "不足"}。'
    "「足够」= 材料能支撑一个带 doc_id#chunk_id 引用的完整回答；「不足」= 材料缺少关键信息。"
    "不要输出 JSON 以外的任何内容。"
)

JSON_RE = re.compile(r"\{[^{}]*\}")


def build_messages(question, hits):
    materials = "\n\n".join(
        f"[{hit['doc_id']}#{hit['chunk_id']}] {hit['text']}" for hit in hits
    )
    return [
        {"role": "system", "content": JUDGE_SYSTEM},
        {"role": "user", "content": f"材料：\n{materials}\n\n问题：{question}"},
    ]


class JudgeError(Exception):
    """评估输出无法解析：按降级处理，不抛给用户。"""


def parse_verdict(raw):
    """把模型输出收敛成 (scores, verdict)；解析不了就抛 JudgeError。"""
    match = JSON_RE.search(raw or "")
    if not match:
        raise JudgeError("输出里没有 JSON")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        raise JudgeError("JSON 解析失败")
    scores = {}
    for key in ("相关性", "覆盖性", "充分性"):
        value = data.get(key)
        if not isinstance(value, int) or not 1 <= value <= 5:
            raise JudgeError(f"维度分缺失或越界：{key}={value!r}")
        scores[key] = value
    verdict = data.get("判定")
    if verdict not in (VERDICT_SUFFICIENT, VERDICT_INSUFFICIENT):
        raise JudgeError(f"判定取值非法：{verdict!r}")
    return scores, verdict


def judge(question, hits, complete):
    """返回 {"verdict", "scores", "degraded"}。complete 抛任何异常都按放行降级。"""
    try:
        raw = complete(build_messages(question, hits))
        scores, verdict = parse_verdict(raw)
        return {"verdict": verdict, "scores": scores, "degraded": False}
    except Exception as exc:  # ChatError / JudgeError 同等待遇：放行
        return {
            "verdict": VERDICT_SUFFICIENT,
            "scores": {},
            "degraded": True,
            "why": str(exc)[:120],
        }
