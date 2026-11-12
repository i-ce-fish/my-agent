# 当前需求

## 接力卡（新对话先读）

- 当前：R1 ACCEPTED；R2 开发 `VERIFIED`（等我说「r2通过」），学习 `OPEN`（DP-R2-1 理由未过）
- 模式：「需求驱动开发 + 决策前置」，旧 L0–L3 / 复习债作废，不补考
- 上一条证据：R2 真实 CLI 三跑（正常 2 条引用可回查 / 零命中拒答 / 有命中但答不了拒答）+ ingest 回归 + 37 单测 OK
- 上一条代码：`src/ask.py` + `tests/test_ask.py`；`TOP_K = 3` 仍是占位值，无业务依据
- 下一步：问我 DP-R2-2（`TOP_K` 先取值还是等 R4）→ 再定 R2 是否 ACCEPTED、是否 commit
- 不要做：不写权限/多轮/API/向量库；不改 `ingest.py` 契约、`chat.py`、`structured.py`
- 待复习：无。DEC-01 仍 `DECIDED`，靠 R2 同类决策判；DEC-02 理由未过，已记 decisions.md
- 未提交：R1/R2 代码与协议重写还在工作区未 commit，等你发话

## R1 文档入库 + 幂等重建（ACCEPTED）

- 场景：S1，`python3 -m src.ingest docs/fixtures --user alice`
- 结果：新增 11 chunk；二次执行「无变更，总计 11 chunk」；10 个单测通过（unittest）
- 学习：DEC-01 内容哈希定身份，`DECIDED`（你的「看行号」预测被实测推翻）

## R2 引用问答 + 拒答（VERIFIED，待 ACCEPTED）

- 场景：S1，`python3 -m src.ask "部署后 502 怎么排查" --user alice`
- 开发目标：回答关键结论带 `doc_id#chunk_id`；无依据时明确拒答
- 学习目标：DP-R2-1「引用由谁生成、怎么校验」、DP-R2-2「`TOP_K` 先取几」（清单见 `requirements.md`，2 项均锁定）
- 产品作用：答案可核对；学习作用：训练「可核对」的契约设计（同一套身份思维换约束）
- 工程反馈：回答 + 引用 + 拒答输出 + trace 行
- 学习反馈：你选一个 + 预测「库里没有时会看到什么」（预测已记：只说「打印 拒答」，漏了原因与退出码）
- 验收 正常：可答题给出 ≥1 条可核对引用（引用能回查到原 chunk 文本）
- 验收 异常：库里没有的问题返回拒答，不编造引用
- 验收 回归：R1 的 ingest 幂等仍成立
- 非目标：不做权限过滤（R3）、不做多轮记忆（R5）、不做向量检索（R4）
- 预估：≤2 次会话
