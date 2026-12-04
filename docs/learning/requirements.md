# 需求池

状态：`DRAFT / READY / BUILDING / VERIFIED / ACCEPTED / PARKED`
学习：`NOT_STARTED / OPEN / DECIDED / TRANSFERRED`（只有 TRANSFERRED 算掌握）

规则：WIP=1；READY 必须有目标、作用、反馈、验收、非目标、终端场景；单需求 ≤3 次会话。

| ID | 目标（用户可见行为） | 作用 | 反馈 | 场景 | 优先级 | 开发 | 学习 |
|---|---|---|---|---|---|---|---|
| R1 | 用户能登记 Markdown 文档；重复执行不重复建索引 | 知识可检索；训练 loader/splitter | ingest 输出、索引统计、重复执行结果 | S1 | P0 | ACCEPTED | DECIDED |
| R2 | 回答中的关键结论带 `doc_id#chunk_id`；证据不足时拒答 | 答案可核对；训练引用/忠实度/拒答边界 | 回答 + 引用列表 + 拒答输出 | S1 | P0 | ACCEPTED | OPEN |
| R3 | 召回前按用户/团队过滤；未授权文档不泄露 | 数据安全；训练权限边界 | alice/bob 同题对比 + 空结果/403 | S2 | P0 | ACCEPTED | OPEN |
| R4 | 精确词和语义改写都能召回；结果可重排 | 提升召回质量；训练 BM25/向量/重排 | 命中样例 + Recall@K | S2 | P1 | ACCEPTED | OPEN |
| R5 | 追问能消解指代；会话内记忆有效 | 多轮体验；训练 context/memory | 两轮对话输出 + trace | S3 | P1 | ACCEPTED | DECIDED |
| R6 | 检索不足时最多重试 2 次并说明失败；**承接**：ask 接入混合检索 + 相关性门槛（R4 缺口） | 自主检索；训练有界循环 | trace 中 rewrite/retry 次数 + 最终回答 | S3 | P1 | ACCEPTED | DECIDED |
| R7 | API/SSE 流式输出；token 鉴权 401/403；错误可观察 | 可交付；训练 streaming | `curl -N` 输出 + 错误码 | 交付 | P2 | ACCEPTED | DECIDED |
| R8 | 20 题 eval；trace 能定位失败环节 | 质量可量化；训练 eval/tracing | eval 报告 + trace 样例 | 交付 | P2 | ACCEPTED | DECIDED |
| R9 | 发布/写操作前需要人工审批 | 保留原路线的工作流能力 | 批准/拒绝/恢复记录 | 可选 | P2 | PARKED | NOT_STARTED |
| R10 | 远期历史可检索 + 中期消息摘要（R5 拆出，验证信号：R8 eval 出现第 3 轮起答错） | 长会话体验 | 长会话多轮输出 + trace | S3 远期 | P2 | PARKED | NOT_STARTED |

## 决策点清单（进 READY 时锁定，锁定后只减不增）

规则：每个 DP 必须有验证时点（`本需求 AC` 或 `后续 Rn + 信号`）；新增 DP 要退回 DRAFT 重过 READY。
需求 ACCEPTED 后压成一行：`DP-Rx-n → DEC-nn`。

| ID | 需求 | 类型 | 问题 | 候选（只列名） | 验证时点 | 状态 |
|---|---|---|---|---|---|---|
| DP-R2-1 | R2 | 契约 | 引用由谁生成、怎么校验 | 模型内联+程序校验 / 程序末尾生成 / 相似度回填 | R2·正常「≥1 条可核对引用」 | DECIDED → DEC-02 |
| DP-R2-2 | R2 | 参数 | ~~`TOP_K` 先取几~~ | ~~3 / 6 / 等 R4~~ | — | DROPPED：不满足「读代码判不出对错」——命中分布一测就定，属 AI 自主范围（2026-11-12） |
| DP-R3-1 | R3 | 契约 | 文档的 team/owner 存哪、谁写 | frontmatter 内联 / 独立 acl.json / ingest 按目录参数 | R3·异常「bob 看不到任何内容」 | DECIDED → DEC-03 |
| DP-R3-2 | R3 | 契约 | 未登记 ACL 的文档默认可见吗 | fail-closed 默认拒绝 / fail-open 默认放行 / 入库即报错 | R3·异常 + R1 回归重跑 | DROPPED：选项差异不改用户可见行为，且 ② 描述自相矛盾；按 ingest 既有 skip 语义收口（缺 ACL → 该篇不入索引） |
| DP-R3-3 | R3 | 职责边界 | 过滤放在检索的哪一层 | `retrieve()` 内先过滤 / 入口外过滤后截断 / 双轨校验 | R3·异常「不进入上下文」 | DECIDED → DEC-04 |
| DP-R3-4 | R3 | 契约 | 调用者身份与团队从哪来 | `users.json` 映射 / `--team` 调用方自证 / `.env` 单用户 | R3·正常+异常（alice/bob 对比） | DECIDED → DEC-05 |
| DP-R4-1 | R4 | 契约 | 「语义改写」的能力从哪来 | LLM 查询改写（现有 chat 接口）/ 手工同义词表 / 等 embedding 端点 | R4·正常「硬改写集 Recall@3」 | DECIDED → DEC-07 |
| DP-R4-2 | R4 | 职责边界 | 改写通道与词法通道怎么合并 | RRF 融合 / 加权分数 / 只取其一 | R4·正常「硬改写 Recall@3」 | DECIDED → DEC-08（理由不计通过） |
| DP-R4-3 | R4 | 评测 | Recall@K 的 K、gold 粒度、题集规模 | doc 级 K=3、10 题 / chunk 级 K=3、20 题 / doc 级 K=5、10 题 | R4·正常（本需求直接验证） | DECIDED → DEC-09（chunk 级 K=3、17 题） |
| DP-R4-4 | R4 | 契约 | 要不要重排、用什么重排 | 不重排 / 规则融合 / LLM 打分重排 | R4·正常 + R8 的 eval 复用 | DECIDED → DEC-10（top-8、温度 0、可降级） |
| DP-R5-1 | R5 | 契约 | 会话身份与记忆存放 | 进程内 dict / `sessions/<id>.json` 落盘 / `--history` 调用方传 | R5·正常 + 异常②（跨用户复用 session） | DECIDED → DEC-11（落盘） |
| DP-R5-2 | R5 | 职责边界 | 指代消解放在哪一层 | 检索前独立 rewrite 调用 / 拼进 ask 同一次调用 / 规则拼接 | R5·正常（`resolved_query` 命中 gold）+ 异常③（模型不可用降级） | DECIDED → DEC-12（独立 rewrite） |
| DP-R5-3 | R5 | 失败模式 | 上轮拒答/无权后历史怎么用 | 原样保留 / 清空记忆 / 保留但标注「该轮无依据」 | R5·异常①（拒答后追问不编造） | DECIDED → DEC-13（原样 + 可见性标签） |
| DP-R5-4 | R5 | 参数族 | 记忆存什么粒度、留几轮（N） | Q+答案全文 / Q+resolved+refs / 只留 1 轮 resolved；N=3/5/10 | R5·正常（第 3 轮）+ R8 eval 承接 | DECIDED → DEC-14（①粒度，N 实测定）+ PARAM-07 |
| DP-R6-1 | R6 | 职责边界 | 相关性/切题评估谁判定 | 独立 LLM judge 调用 / 程序规则阈值 / 不评估靠回答自评 | R6·正常 + 异常（耗尽说明失败） | DECIDED → DEC-15（LLM judge，同接口温度 0，不引入决策模型——可行性探索已记） |
| DP-R6-2 | R6 | 失败模式 | 重试时改变什么 | 按因三分支：相关性不足→rewrite / 通道空手→换通道（非扩 K，已实测否决）/ 权限·语料不足→直接拒答 | R6·正常（第 2 次命中） | DECIDED → DEC-16 |
| DP-R6-3 | R6 | 契约 | ask 判定范围是否含 rerank | RRF top5（口径同 R5）/ rerank 后 top5（R5 判定口径需重验） | R6 回归（demo9 重排后 top5 口径重验） | DECIDED → DEC-17（重排后 top5；R5 口径同步修订） |
| DP-R6-4 | R6 | 参数族 | 相关性门槛的依据形态 | ① R4 17 题定线 ② 另造对照题定线 ③ 双信号 ④ 不设数值分数线、judge 直出判定 | R6·正常+异常；false-reject 率交 R8 承接 | DECIDED → DEC-18（④，无拟合参数） |
| DP-R6-5 | R6 | 失败模式 | 耗尽后用户看到什么 | 拒答+说明 / 低置信答案+标注 | R6·异常 | DECIDED → DEC-19（拒答+说明，正确性优先） |

R7 清单已锁定（4 项，2026-12-03 你确认计划门后写入），锁定后只减不增：

| ID | 需求 | 类型 | 问题 | 候选（只列名） | 验证时点 | 状态 |
|---|---|---|---|---|---|---|
| DP-R7-1 | R7 | 契约 | 鉴权失败的表现形态 | 401/403 状态码直接拒 / 统一 200+错误体 / 裸连接断开 | R7·异常（curl 输出与状态码） | DECIDED → DEC-20（理由部分成立：缺「HTTP 语义层可观察」判据，不计通过） |
| DP-R7-2 | R7 | 契约 | SSE 流内错误的载体 | `data:` JSON 带 `type` 字段（error 为终止帧，不用 done 收尾）/ SSE `event: error` 帧 / 中断流+HTTP 状态码 | R7·异常（模型中途失败、拒答） | DECIDED → DEC-21（理由成立） |
| DP-R7-3 | R7 | 职责边界 | 流式与现有非流式 `chat_completion` 的关系 | 复用同一调用改流式参数 / 新增流式出口、非流式不动 / 非流式基于流式实现 | R7·回归（101 单测零改动） | DECIDED → DEC-22（选 B；理由部分成立：漏漂移代价，不计通过） |
| DP-R7-4 | R7 | 契约 | 问答接口形态 | `POST /ask` JSON body / `GET /ask?q=` / ask+search 两接口都暴露 | R7·正常（curl 命令形态） | DECIDED → DEC-23（选 A；理由部分成立：漏「契约面最小」判据，不计通过） |

R8 清单已锁定（7 项，2026-12-03 你确认后写入），锁定后只减不增。含两条承接行：DP-R6-4 false-reject 验证、DEC-10 标题块注记。

| ID | 需求 | 类型 | 问题 | 候选（只列名） | 验证时点 | 状态 |
|---|---|---|---|---|---|---|
| DP-R8-1 | R8 | 失败模式 | eval 走真实模型还是 stub | A 真实模型端到端 / B stub 确定性 / C 双轨（stub 门禁+真实定期） | R8·异常（上游抖动时报告稳定性）+ 回归可复现性 | DECIDED → DEC-24（A；理由部分成立：缺「浮动/抖动如何兜」，不计通过） |
| DP-R8-2 | R8 | 契约 | 答案正确性谁判 | A 程序规则（status+引用回查） / B LLM-as-judge 打分 / C 规则打底+judge 复核分歧 | R8·AC（可答/不可答判定）+ false-reject 率（承接 DP-R6-4） | DECIDED → DEC-25（B 变体：分解式判定+程序回验；judge 失败标「无法判定」不自动判） |
| DP-R8-3 | R8 | 契约 | 题集构成与标注口径 | A 复用 17 题+新增 3 可答 5 不可答 5 引用定位 / B 全新造 20 题 | R8·AC（20 题分布） | DECIDED → DEC-26（B；选 B 判据成立：场景多样性只有重造才有。时效性/错误信息需扩语料，撞 R8 非目标，你选②收缩，这两类场景你明确不做） |
| DP-R8-4 | R8 | 契约 | 引用定位题判定口径 | gold∈top5（沿用 R5/R6 口径）/ gold∈citations（进答案的引用） / 双层 | R8·AC（引用定位 5 题）+ DEC-10 承接行 | DECIDED → DEC-27（C 双层；理由过泛「准确性」无区分度，不计通过，重考） |
| DP-R8-5 | R8 | 参数族 | 验收门槛数值（通过率下限） | 按题类分设 / 总分一刀切 / 不设线只看报告 | R8·AC（依据须可验证，§4.7） | DECIDED → DEC-28 + PARAM-09（A；依据=后果排序 编造>拒答>偏格：不可答 5/5、可答 ≥9/10、引用检索列 5/5 + citations ≥3/5） |
| DP-R8-6 | R8 | 承接 | DP-R6-4 false-reject 验证信号 | judge 直出判定的误拒率在 eval 中量化 | R8·AC（报告含 false-reject 统计） | DECIDED（承接落实：false-reject=可答题中 status=reject 的题数，逐题带 trace_id，不占通过名额） |
| DP-R8-7 | R8 | 承接 | DEC-10 重排偏好标题块 | 引用定位 5 题观察 top1 是否被标题块占据 | R8·AC（报告含 top1 分布） | DECIDED（承接落实：报告列每题重排后 top1 是否标题块，5 题汇总；从 DEC-27「检索命中」列取数） |

R8 READY 卡（2026-12-03 你确认锁定）：开发目标=新增 `experiments/eval_qa.py` + `tests/scenarios/qa_eval.json`，跑通端到端问答链路，报告按环节定位失败；正常=10 可答全 answer 且引用可回查、5 不可答全 reject/deny 不编造、5 引用定位 gold 命中；异常=单题模型失败该题记失败不中断；回归=110 单测全绿、R4 检索 eval 结果不变；非目标=只测量不调参、不做 CI、不测 serve 层、不扩 fixtures；预估 ≤3 会话；场景=交付外壳。基线：`python3 -m experiments.eval_qa` No module exit=1（2026-12-03 实跑），现状只有检索层 17 题 eval，问答链路无评测。

R7 READY 卡（2026-12-03 计划门确认）：开发目标=新增 `src/serve.py`（HTTP+SSE），复用 `ask.answer_question`，不改 ask/search 内部与 CLI；正常=`curl -N` 流式增量 + 带 `doc_id#chunk_id` 引用的答案；异常=无 token 401、错 token 403、无依据题拒答语义可见；回归=101 单测全绿 + CLI 输出不变；非目标=不做前端、不做多进程并发、不做 eval（R8）、不接新 agent 逻辑；预估 ≤3 会话。基线：`curl 127.0.0.1:8000/ask` 连接拒绝 exit 7，`src/` 无 HTTP 模块（2026-12-03 实跑）。

R6 清单已锁定（5 项，2026-11-27 你确认计划门后写入），锁定后只减不增。承接：DP-R6-4 的 false-reject 率验证信号由 R8 在其 READY 时承接一行（R8 未 READY，先记此处）。

规则：验证时点写 `后续 Rn` 的，那个需求的清单里必须有一行承接，否则两个需求都不算 READY；验证时点写不出来的 DP 不是决策点，AI 自己定。

R2 已知盲区：它没有 false-reject 验收（「库里有答案却被拒答」测不到），所以 `TOP_K` 变小的危害在 R2 内不可观测。这条不补 AC，只记录。

R3 清单已收口（3 DECIDED + 1 DROPPED）；R4 清单 4 项已锁定（2026-11-17），锁定后只减不增；全部 DECIDED：DP-R4-1→DEC-07、DP-R4-2→DEC-08（理由不计通过）、DP-R4-3→DEC-09、DP-R4-4→DEC-10（11-18）。
R5 清单已收口（4 项 DECIDED，2026-11-24 ACCEPTED），锁定后只减不增：DP-R5-1→DEC-11、DP-R5-2→DEC-12（理由不计通过）、DP-R5-3→DEC-13（理由不计通过）、DP-R5-4→DEC-14 + PARAM-07。远期检索/中期摘要拆为 R10 `PARKED`，验证信号写在其目标列。
R5 实现期变更（2026-11-24，已验证）：① `502.md` 新增兜底段 L21-24（`502#c535ea41fd`），原 gold「回归验证段」答不了「还是不行怎么办」；② `TOP_K` 3→5（PARAM-01 按实测重算，top5 全属同文档）；③ DEC-11 两处修订（缺省无状态、他人复用不落盘）。AC 正常定为「top5 含兜底段 gold `502#c535ea41fd`」（2026-11-24 你确认，与 `TOP_K=5` 对齐）。

> 2026-11-10 修订：原先「DP 必须绑定当前需求验收项、绑不上就 DROPPED」已废除——它把验收缺陷转嫁给了决策点。`DP-R2-2` 因此从 `DROPPED` 恢复为 `OPEN`。

## 里程碑（只做验收汇总，不驱动下一步）

- M1：R1+R2 ACCEPTED → S1 通过。
- M2：R3+R4 ACCEPTED → S2 通过。
- M3：R5+R6 ACCEPTED → S3 通过。
- M4：R7+R8 ACCEPTED → 交付通过。

## 下一步

M1 通过：R1（2026-11-10）、R2（2026-11-15）ACCEPTED → S1 完成。
M2 通过：R3（11-17 复认，含 DEC-06）+ R4（11-18 ACCEPT）→ S2 完成。
R4 已 ACCEPTED（11-18）：chunk 级硬改写 3/7 → 7/7、简单 10/10、75 单测。R6 需承接 R4 的两个缺口：ask 接入混合检索、相关性门槛。
R5 已 ACCEPTED（11-24）：两轮 AC + 异常①②③ 全过，AC 正常按 top5 判定。
**R6 已 ACCEPTED（2026-12-02 你复认）→ S3/M3 通过**（M3=R5+R6）。R4 两缺口（ask 混合检索、相关性门槛）随 R6 收口；长会话交给 R10。
R7 已 ACCEPTED（2026-12-03 你复认「R7 通过」）：API/SSE、401/403、错误帧、110 单测全过。
**R8 已 ACCEPTED（2026-12-03 你复认）→ M4 通过（R7+R8）**。交付收口剩：README / architecture 口述 / R6-R8 提交。
旧学习考核（L0–L3 / 复习债）作废，不补考；掌握改由后续同类决策验证。

## 规则

- 新需求随时进池，但不能插队；WIP=1。
- 需求写用户可见行为，不写“用某个框架/数据库”。
- 技术选型写 `docs/architecture.md`，不写进需求。
- 无法追溯到 S1/S2/S3 的需求，默认 PARKED。
- 当前需求未 ACCEPTED，不主动开新需求。
