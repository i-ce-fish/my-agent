"""会话记忆：落盘 `sessions/<id>.json`（DEC-11），只保留近期 N 轮（DEC-14 / PARAM-07）。

只存四类字段：`q` / `answer` / `resolved` / `status`+`refs`，外加提问人快照 `user`。
不存文档正文，不存他人会话。
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SESSIONS = ROOT / "sessions"

KEEP_TURNS = 3  # PARAM-07：假设值，证伪方法见 architecture.md
ANSWER_LIMIT = 400  # DEC-14：单条答案入文件前截断
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class MemoryError(Exception):
    """会话文件不可用（非法 id 或 IO 失败）。"""


def session_path(sessions_dir, session_id):
    """把 session_id 收敛成安全文件名，防止路径穿越。"""
    if not SESSION_ID_RE.match(session_id or ""):
        raise MemoryError(f"会话 id 只能用字母、数字、下划线、连字符：{session_id!r}")
    return Path(sessions_dir) / f"{session_id}.json"


def load_turns(path, user):
    """返回 (turns, mismatch)。文件缺失或损坏一律按空历史处理，不抛错。"""
    if not path.exists():
        return [], False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return [], False
    if not isinstance(data, dict):
        return [], False
    if data.get("user") != user:
        return [], True
    turns = data.get("turns")
    return (turns if isinstance(turns, list) else []), False


def clip(text, limit=ANSWER_LIMIT):
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def append_turn(path, session_id, user, turn, keep=KEEP_TURNS):
    """追加一轮并只保留最近 keep 轮；返回落盘后的会话字典。"""
    turns, _ = load_turns(path, user)  # 他人会话在这里被丢弃，不继承
    turns.append(turn)
    payload = {"session_id": session_id, "user": user, "turns": turns[-keep:]}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        raise MemoryError(f"会话文件写入失败：{exc}") from None
    return payload


def format_history(turns):
    """把历史排成 rewrite prompt 用的文本块。

    DEC-13：`reject` / `deny` 轮次只留状态与指代，答案正文不进上下文。
    """
    lines = []
    for turn in turns:
        lines.append(f"用户：{turn.get('q', '')}")
        status = turn.get("status", "")
        if status in ("reject", "deny"):
            lines.append(f"助手：（该轮无可用材料，status={status}，未产生答案）")
            continue
        refs = "、".join(turn.get("refs") or []) or "无"
        lines.append(f"助手：{turn.get('answer') or ''}（status={status}；引用：{refs}）")
    return "\n".join(lines)
