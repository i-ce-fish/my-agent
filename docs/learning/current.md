# 当前需求

## R8 20 题端到端 eval（ACCEPTED 2026-12-03，M4 通过）

- 状态：`ACCEPTED`（2026-12-03 你复认）；场景=交付外壳，M4 = R7+R8 已收口
- 实现：新 `experiments/eval_qa.py` + `tests/scenarios/qa_eval.json`（20 题：10 可答 / 5 不可答 / 5 引用定位，只用现有 4 篇语料）；新 `tests/test_eval_qa.py` 14 例；`src/ask.write_trace` 改为返回记录（供 eval 取 trace_id，调用点行为不变）
- 验收 正常：真实模型全量 20 题、328s，可答 10/10、不可答 5/5、引用定位检索 5/5 + 引用 5/5，门槛通过（`artifacts/eval_qa.json`）
- 验收 异常：坏 base_url 注入 → 两题各记「单题执行失败：连不上接口」不中断，报告仍产出、exit=1；核查器不可用 → 该题「无法判定」不占通过名额
- 验收 回归：124 单测（110 旧 + 14 新）；CLI 502 exit=0 / 拒答 exit=2 / bob deny exit=3；R4 检索 eval Recall@3 四路全平（重排 top1 8→7、6→5 属模型浮动，非本次改动）
- 决策：DP-R8-1..7 全 `DECIDED`（DEC-24..28）；DEC-25 理由成立，DEC-24 / 26 / 27 部分成立不计通过
- 观察：5 道引用定位题 top1 均非标题块，DEC-10 标题块偏好在这批题上未复现
- 下一步：你复认 R8 → M4 收口（R7+R8）；之后才谈提交、README、10 分钟口述

## 接力卡（新对话先读）

- 当前：R1–R8 全 `ACCEPTED`；**S1/S2/S3、M3、M4 全部通过**；无在建需求
- 模式：「需求驱动开发 + 决策前置」；旧 L0–L3 / 复习债作废，不补考
- 上一条证据：R8 全量 eval 连跑两轮均门槛通过；判定 20/20 一致，重排 top5 仅 6/20 一致（浮动见 evidence 2026-12-03 复跑对比）
- 下一步：交付收口——README / architecture 口述（north-star 交付外壳项）；R6、R7、R8 均未提交，是否提交及怎么拆你定
- 不要做：不扩 fixtures 语料、不做时效性/错误信息场景（你 2026-12-03 明确不做）、不据 eval 结果调参（调参另开需求）、不接 CI
- 待复习：DEC-01..28 全 `DECIDED`，无 `TRANSFERRED`；DP-R5-1/2/3、DP-R4-2、DP-R7-1/3/4、DP-R8-1/3/4 理由不计通过，换约束时重考
- 已提交：R4 `b546df4`；R5 `6ce26fb` / `f01734e` / `f0d2be3`；R6、R7、R8 均未提交

## 已完成需求的收口（一行一条）

- R7 API/SSE（ACCEPTED 2026-12-03）：`src/serve.py` + `ask.chat_completion_stream`（DEC-20..23）；110 单测；SSE 正常/异常/联调全过
- R6 Agentic 检索（ACCEPTED 2026-12-02）：`src/judge.py` + ask 重试链（DEC-15..19）；S3/M3 通过
- R5 多轮记忆（ACCEPTED 2026-11-24）：会话落盘 + 独立改写（DEC-11..14）；AC 按重排后 top5 判定
- R1–R4（ACCEPTED 2026-11-10..18）：入库幂等、引用可核对、ACL 过滤、混合检索 7/7（DEC-01..10）
