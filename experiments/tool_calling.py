"""有界 Agent Loop 实验：最多四轮模型请求、三次时间工具执行。"""

import argparse
from datetime import datetime, timezone
import json
import socket
import sys
from urllib import error, request

from src.chat import ChatError, ROOT, load_config


MAX_ROUNDS = 4
MAX_TOOL_CALLS = 3
TOOLS = [{
    "type": "function",
    "function": {
        "name": "get_current_time",
        "description": "读取程序运行环境的当前 UTC 时间。无需参数。",
        "parameters": {
            "type": "object", "properties": {}, "required": [],
            "additionalProperties": False,
        },
    },
}]
SYSTEM_PROMPT = (
    "你是工具调用实验助手。用户询问当前时间时，必须调用 get_current_time，"
    "不能猜测时间。按用户要求决定是否需要继续读取时间；"
    "每轮最多调用一次工具，收到结果后再决定下一步。"
    "获得所需结果后，用中文简短回答并明确时区。"
)


def dispatch_tool(call):
    """模型只能选择白名单工具；参数必须是空 JSON 对象。"""
    if not isinstance(call, dict) or call.get("type") != "function":
        raise ChatError("拒绝执行：工具调用类型错误。")
    function = call.get("function")
    if not isinstance(function, dict) or function.get("name") != "get_current_time":
        raise ChatError("拒绝执行：未知工具，仅允许 get_current_time。")
    arguments = function.get("arguments")
    if not isinstance(arguments, str):
        raise ChatError("拒绝执行：工具参数必须是 JSON 字符串。")
    try:
        arguments = json.loads(arguments)
    except ValueError:
        raise ChatError("拒绝执行：工具参数不是合法 JSON。") from None
    if not isinstance(arguments, dict) or arguments:
        raise ChatError("拒绝执行：get_current_time 只接受空对象参数。")
    return json.dumps({"utc_time": datetime.now(timezone.utc).isoformat()},
                      ensure_ascii=False)


def request_message(config, messages, timeout, allow_tools):
    payload = {"model": config["OPENAI_MODEL"], "messages": messages,
               "stream": False, "tools": TOOLS,
               "tool_choice": "auto" if allow_tools else "none"}
    req = request.Request(
        config["OPENAI_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + config["OPENAI_API_KEY"],
                 "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as response:
            result = json.load(response)
        if not isinstance(result, dict) or "error" in result:
            raise ChatError("接口返回了错误响应。")
        choice = result["choices"][0]
        message = choice["message"]
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise ChatError("接口没有返回有效的 assistant 消息。")
        if message.get("refusal"):
            raise ChatError("模型拒绝了请求。")
        if choice.get("finish_reason") not in ("stop", "tool_calls"):
            raise ChatError("模型未正常结束，停止实验。")
        return message
    except error.HTTPError as exc:
        exc.close()
        raise ChatError(f"接口请求失败（HTTP {exc.code}）。") from None
    except (TimeoutError, socket.timeout):
        raise ChatError("请求超时，停止实验；不自动重试。") from None
    except error.URLError:
        raise ChatError("无法连接接口，请检查网络和接口地址。") from None
    except (ValueError, UnicodeError, KeyError, IndexError, TypeError, AttributeError):
        raise ChatError("接口响应格式错误，停止实验。") from None
    except OSError:
        raise ChatError("网络读取失败，停止实验。") from None


def run_experiment(config, prompt, timeout=30):
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}]
    tool_count = 0
    for round_number in range(1, MAX_ROUNDS + 1):
        # 末轮只用于收尾，避免执行工具后没有剩余模型请求可消费结果。
        allow_tools = round_number < MAX_ROUNDS and tool_count < MAX_TOOL_CALLS
        print(f"[模型调用 {round_number}/{MAX_ROUNDS}] 已执行工具 {tool_count}/{MAX_TOOL_CALLS}", flush=True)
        assistant = request_message(config, messages, timeout, allow_tools=allow_tools)
        calls = assistant.get("tool_calls")
        if calls is None or calls == []:
            content = assistant.get("content")
            if not isinstance(content, str) or not content.strip():
                raise ChatError("模型未返回有效的最终回答。")
            print("[最终回答] " + content, flush=True)
            print("[循环结束] 模型返回最终回答；未自动校验任务语义是否完成", flush=True)
            return
        if not isinstance(calls, list) or len(calls) != 1:
            raise ChatError("每轮必须恰好一个工具调用，拒绝执行。")
        if not allow_tools:
            raise ChatError("达到模型轮数或工具调用上限，任务未完成；停止执行。")
        call = calls[0]
        if not isinstance(call, dict) or not isinstance(call.get("id"), str) or not call["id"].strip():
            raise ChatError("工具调用缺少有效 id，拒绝执行。")
        tool_result = dispatch_tool(call)
        tool_count += 1
        print("[工具请求] " + json.dumps(call, ensure_ascii=False), flush=True)
        print("[工具结果] " + tool_result, flush=True)
        messages.append({"role": "assistant", "content": assistant.get("content"),
                         "tool_calls": calls})
        messages.append({"role": "tool", "tool_call_id": call["id"],
                         "content": tool_result})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", nargs="?", default="现在的 UTC 时间是什么？请查工具后回答。")
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    if args.timeout <= 0 or not args.prompt.strip():
        parser.error("输入不能为空，timeout 必须大于 0。")
    try:
        run_experiment(load_config(ROOT / ".env"), args.prompt, args.timeout)
        return 0
    except (ChatError, OSError) as exc:
        message = str(exc) if isinstance(exc, ChatError) else "无法读取 .env，请检查文件权限。"
        print("[实验失败] " + message, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("[实验取消]", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
