# 当前需求

## R6 Agentic 检索 + 有界重试（VERIFIED 2026-11-28，待复认 ACCEPTED）

- 状态：`VERIFIED`，待你复认 `ACCEPTED`；场景 S3；R6 认下则 S3/M3 通过（M3=R5+R6）
- 实现：新 `src/judge.py`（DEC-15/18）；`ask.answer_question` 加 R6 链路（embed/judge/rerank/rephrase 注入，缺省仍走原词法路径，旧测试零改动）；`retrieval` 加 vector-only 出口与 `meta.acl_blocked`；stub 模型扩展 judge/重排桩；PARAM-08
- 验收：正常 h1 拒答→可答（gold 引用第 1）；异常=无依据题耗尽拒答 exit=2、judge 超时降级放行、bob 复用 session「无可见资料」exit=3（首跑回归已修：acl_blocked 信号，补单测）
- 回归：101 单测（92 旧+9 新）、R4 eval 四路与 11-18 完全一致、R5 demo10 两轮过（重排后 top5 含 gold 502#c535ea41fd）
- 待 R8 承接：judge false-reject 比例（DEC-18 重审条件）、重排偏好取舍（DEC-10 注记）
- 学习：DP-R6-1..5 全 `DECIDED`；TRANSFERRED 待换约束重考

## 接力卡（新对话先读）

- 当前：R1–R5 `ACCEPTED`（R5 收口 2026-11-24）；**R6 `VERIFIED`（2026-11-28，待复认 ACCEPTED），R6 认下则 S3 通过（M3=R5+R6）**
- 模式：「需求驱动开发 + 决策前置」，旧 L0–L3 / 复习债作废，不补考
- 上一条证据：R5 两轮 `demo9` exit=0，轮2 `resolved_query=502 按三步排查后仍无法定位怎么办`、gold `502#c535ea41fd` 排第 2（top5 内）；异常①②③ 全过；92 单测 OK；R4 eval 四路 Recall@3 全平
- R5 基线（2026-11-20）：轮2 命中 502 两段仍「拒答」exit=2。根因已查清：语料里没有「还是不行怎么办」的依据，gold 标错段（见 evidence 2026-11-24）
- 下一步：你复认 R6 `ACCEPTED` → S3/M3 通过；未认前不动代码。之后是 R7（API/SSE）或 R8（eval），R8 READY 时要承接 DP-R6-4 的 false-reject 验证行
- 不要做：不建向量库、不接外部 embedding、不做中期摘要/远期检索（R10 `PARKED`）、不做意图分类路由
- 待复习：DEC-01..14 全 `DECIDED`，无 `TRANSFERRED`；DP-R5-1/2/3 理由缺判据不计通过——R6 未开，这几项只能等 R8 或你另开需求时才可能重考
- 已提交：R4 `b546df4`；R5 实现 `6ce26fb`、top5 口径 `f01734e`、收口 `f0d2be3`

## R5 多轮指代 + 会话记忆（ACCEPTED 2026-11-24）

- 状态：`ACCEPTED`（2026-11-24，你确认）；命令 `python3 -m src.ask "那如果还是不行呢" --user alice --session demo7`
- 开发目标：同一 session 第二轮能消解指代并命中 `502.md` 兜底段 chunk；他人复用 session 不串记忆
- 学习目标：DEC-11..14 全 `DECIDED`；DP-R5-1/2/3 理由不计通过（缺「记忆归系统所有」「可分离可归因」「无依据与权限是两层失败」）
- 验收 正常（实跑过，2026-11-24 改 top5 口径）：轮1「部署后 502 怎么排查」→ 轮2「那如果还是不行呢」；`resolved_query` 非空含 502 语义，**top5 含兜底段 gold `502#c535ea41fd`**，答案带可核对引用，exit=0；判定口径与 `TOP_K=5`（PARAM-01）对齐——送进模型的 5 条就是判定范围
- 验收 异常：① 轮1 拒答（「公司年会在哪办」）后追问仍拒答、不编造；② bob 复用 alice 的 session → 不带入 alice 任何会话内容；③ 模型不可用 → 降级为原句并写 `rewrite_degraded`
- 验收 回归：单轮 `src.ask` / `src.search` 输出与退出码不变；既有 75 单测全绿（现 92）
- 非目标：不做跨会话长期记忆；不把记忆做成检索源（R10）；不接 agent 循环/重试（R6）；R5 不接 ask 混合检索（R6 承接 R4 缺口）
- 参数：`TOP_K` 3 → 5（PARAM-01 已按实测重算）；AC 判定同步改 top5；`--session` 缺省无状态（DEC-11 已修订）
- 决策：落盘 `sessions/<id>.json`（DEC-11）· 独立 rewrite 调用（DEC-12）· 历史原样保留 + 可见性标签（DEC-13）· 粒度 Q+答案+`resolved`+refs、N 实测定（DEC-14 / PARAM-07）

## R4（ACCEPTED 2026-11-18，S2 达成）

- chunk 级 Recall@3 硬改写 3/7 → 7/7、简单 10/10 不退化、75 单测；缺口交 R6（ask 混合检索、相关性门槛）；重排偏好标题块交 R8
