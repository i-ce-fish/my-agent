"""权限边界：文档 ACL（`acl.json` 是唯一真源）+ 用户团队（`users.json`）。

索引里每个 chunk 上的 `team`/`owner` 只是副本，检索时用副本过滤（快），
入口处再用本模块的 acl 交叉校验（准），不一致即 fail-closed。
"""

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ALL_TEAM = "all"
DEFAULT_ACL = ROOT / "docs" / "fixtures" / "acl.json"
DEFAULT_USERS = ROOT / "docs" / "fixtures" / "users.json"


class AuthzError(Exception):
    """面向用户的权限数据错误。"""


def _load_json(path, what):
    path = Path(path)
    if not path.exists():
        raise AuthzError(f"{what} 不存在：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise AuthzError(f"{what}不是合法 JSON：{path}") from None
    if not isinstance(data, dict):
        raise AuthzError(f"{what}顶层必须是对象：{path}")
    return data


def load_acl(path):
    """doc_id -> {team, owner}；缺 team 直接报错，不猜默认值。"""
    raw = _load_json(path, "权限表 acl.json")
    acl = {}
    for doc_id, entry in raw.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("team"), str):
            raise AuthzError(f"权限表条目缺 team：{doc_id}")
        acl[doc_id] = {"team": entry["team"], "owner": entry.get("owner")}
    return acl


def acl_fingerprint(path):
    """acl.json 内容指纹：权限改了但正文没改时，索引也要重写 chunk 副本。"""
    path = Path(path)
    if not path.exists():
        return None
    return hashlib.sha1(path.read_bytes()).hexdigest()


def load_users(path=DEFAULT_USERS):
    """user -> [team, ...]；未登记用户由 team_of() 返回空集合。"""
    raw = _load_json(path, "用户表 users.json")
    users = {}
    for user, teams in raw.items():
        if not isinstance(teams, list) or not all(isinstance(t, str) for t in teams):
            raise AuthzError(f"用户条目的 teams 必须是字符串数组：{user}")
        users[user] = list(teams)
    return users


def teams_of(users, user):
    """未登记用户 = 没有任何团队 = 看不到任何文档（fail-closed，不报错）。"""
    return set(users.get(user, ()))


def can_view(entry, teams):
    """entry 为 None（文档没登记 ACL）时一律不可见。"""
    if not entry:
        return False
    return entry["team"] == ALL_TEAM or entry["team"] in teams
