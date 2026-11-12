"""本地边界测试；模型响应由测试构造，不代表真实接口行为。"""

import contextlib
import io
import unittest
from unittest.mock import patch

from experiments import tool_calling as experiment
from src.chat import ChatError


def tool_call(name="get_current_time", arguments="{}", call_id="call-1"):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": arguments}}


class ToolBoundaryTests(unittest.TestCase):
    def test_invalid_requests_never_read_clock(self):
        candidates = (tool_call("delete_file"),
                      tool_call(arguments='{"path":"/tmp/x"}'),
                      tool_call(arguments="[]"), tool_call(arguments="broken"))
        for candidate in candidates:
            with self.subTest(candidate=candidate), patch.object(experiment, "datetime") as clock:
                with self.assertRaises(ChatError):
                    experiment.dispatch_tool(candidate)
                clock.now.assert_not_called()

    def test_result_is_linked_to_request(self):
        snapshots = []

        def respond(config, messages, timeout, allow_tools):
            snapshots.append((list(messages), allow_tools))
            if len(snapshots) == 1:
                return {"role": "assistant", "content": None, "tool_calls": [tool_call()]}
            return {"role": "assistant", "content": "本地测试最终回答"}

        with patch.object(experiment, "request_message", side_effect=respond), \
                contextlib.redirect_stdout(io.StringIO()):
            experiment.run_experiment({}, "本地协议测试")
        self.assertEqual(len(snapshots), 2)
        messages, allowed = snapshots[1]
        self.assertTrue(allowed)
        self.assertEqual(messages[-2]["tool_calls"][0]["id"], messages[-1]["tool_call_id"])
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertIn("utc_time", messages[-1]["content"])

    def test_two_tool_rounds_preserve_history(self):
        snapshots = []

        def respond(config, messages, timeout, allow_tools):
            snapshots.append(list(messages))
            if len(snapshots) <= 2:
                return {"role": "assistant", "tool_calls": [tool_call(call_id=f"call-{len(snapshots)}")]}
            return {"role": "assistant", "content": "两次读取完成"}

        with patch.object(experiment, "request_message", side_effect=respond), \
                contextlib.redirect_stdout(io.StringIO()):
            experiment.run_experiment({}, "读取两次时间")
        self.assertEqual(len(snapshots), 3)
        self.assertEqual([m["tool_call_id"] for m in snapshots[-1] if m["role"] == "tool"],
                         ["call-1", "call-2"])
        self.assertEqual(len(snapshots[-1]), 6)

    def test_continuous_tool_requests_stop_before_fourth_execution(self):
        response = {"role": "assistant", "content": None, "tool_calls": [tool_call()]}
        output = io.StringIO()
        with patch.object(experiment, "request_message", return_value=response) as request, \
                patch.object(experiment, "dispatch_tool", return_value='{"utc_time":"test"}') as dispatch, \
                contextlib.redirect_stdout(output):
            with self.assertRaisesRegex(ChatError, "任务未完成"):
                experiment.run_experiment({}, "一直读取时间")
        self.assertEqual(request.call_count, 4)
        self.assertEqual(dispatch.call_count, 3)
        self.assertFalse(request.call_args.kwargs["allow_tools"])
        self.assertNotIn("[最终回答]", output.getvalue())

    def test_final_answer_is_allowed_after_three_tools(self):
        responses = [{"tool_calls": [tool_call(call_id=f"call-{i}")]} for i in range(1, 4)]
        responses.append({"content": "三次读取完成"})
        output = io.StringIO()
        with patch.object(experiment, "request_message", side_effect=responses) as request, \
                patch.object(experiment, "dispatch_tool", return_value='{"utc_time":"test"}') as dispatch, \
                contextlib.redirect_stdout(output):
            experiment.run_experiment({}, "读取三次后回答")
        self.assertEqual(request.call_count, 4)
        self.assertEqual(dispatch.call_count, 3)
        self.assertIn("[最终回答] 三次读取完成", output.getvalue())

    def test_invalid_call_stops_loop_without_execution(self):
        candidates = ([tool_call("delete_file")], [tool_call(arguments='{"command":"x"}')],
                      [tool_call(), tool_call(call_id="call-2")], "invalid", [{}])
        for calls in candidates:
            with self.subTest(calls=calls), \
                    patch.object(experiment, "request_message", return_value={"tool_calls": calls}) as request, \
                    patch.object(experiment, "datetime") as clock, \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(ChatError):
                    experiment.run_experiment({}, "非法调用")
                clock.now.assert_not_called()
                self.assertEqual(request.call_count, 1)

    def test_empty_final_answer_is_rejected(self):
        with patch.object(experiment, "request_message", return_value={"content": " "}), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ChatError, "有效的最终回答"):
                experiment.run_experiment({}, "空回答")


if __name__ == "__main__":
    unittest.main(verbosity=2)
