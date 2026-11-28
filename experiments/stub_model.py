"""本地假模型：只为取证「模型侧失败/超时」这类分支，不替代真实模型。

- 改写请求（system 含「查询改写器」）：睡 `--rewrite-delay` 秒，模拟超时。
- 回答请求：从材料里取第一个 `[doc_id#chunk_id]`，据此产出带合法引用的答案。

用法：
    python3 -m experiments.stub_model --port 8099 &
    python3 -m src.ask "部署后 502 怎么排查" --user alice --session demo8 --env /tmp/stub.env
"""

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
import time

REF_RE = re.compile(r"\[([A-Za-z0-9_\-/\.]+#[0-9a-f]{10})\]")


def build_reply(payload, rewrite_delay, judge_delay, judge_verdict):
    messages = payload.get("messages") or []
    system = messages[0].get("content", "") if messages else ""
    user = messages[-1].get("content", "") if messages else ""
    if "查询改写器" in system:
        time.sleep(rewrite_delay)  # 模拟模型超时
        content = "改写结果"
    elif "检索结果评估器" in system:  # R6 judge（DEC-15/18）
        time.sleep(judge_delay)
        content = (
            '{"相关性": 4, "覆盖性": 4, "充分性": 4, "判定": "%s"}' % judge_verdict
        )
    elif "检索结果排序器" in system:  # R4/R6 重排：候选原顺序输出
        content = "\n".join(REF_RE.findall(user))
    else:
        refs = REF_RE.findall(user)
        content = f"按材料处理（{refs[0]}）。" if refs else "拒答"
    return {
        "id": "stub",
        "object": "chat.completion",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--rewrite-delay", type=float, default=5.0, help="改写请求延迟秒数")
    parser.add_argument("--judge-delay", type=float, default=0.0, help="judge 请求延迟秒数（模拟评估超时）")
    parser.add_argument("--judge-verdict", default="足够", choices=["足够", "不足"],
                        help="judge 固定判定（足够/不足）")
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            body = json.dumps(
                build_reply(payload, args.rewrite_delay, args.judge_delay, args.judge_verdict)
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *exc):
            return

    print(f"stub 模型已启动：http://127.0.0.1:{args.port}/v1  rewrite_delay={args.rewrite_delay}s"
          f"  judge_delay={args.judge_delay}s  judge_verdict={args.judge_verdict}")
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
