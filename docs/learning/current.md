# 当前需求

## 接力卡（新对话先读）

- 当前：R3 `ACCEPTED`（2026-11-17 复认，含 DEC-06 拆 `all`/`public`）；学习 `OPEN`；M2 还差 R4
- 模式：「需求驱动开发 + 决策前置」，旧 L0–L3 / 复习债作废，不补考
- 上一条证据：4 身份 × 3 题矩阵——carol 读 `notice`（public）成功、读 `permissions`（all）`[无可见资料]`；61 单测 OK
- 上一条代码：`src/authz.py` 引入 `Viewer(user, teams, known)` + `viewer_of`；`can_view` 三态（public/all/团队）
- 下一步：你复认 R3 → 我 commit；之后 R4 进 READY（先写细 Recall@K 口径与混合检索判据）
- 不要做：不建 `src.search`（R4）、不做重排/向量/登录/401-403（R7）、多轮（R5）、API
- 待复习：DEC-01/02/03/04/05 均停在 `DECIDED`；`TRANSFERRED` 要等换约束重做同类判断，我判不了
- 已提交：`feat(R3): 按团队做权限过滤`、`chore: R2 收口`（见 `git log --oneline`）；工作区干净，`index.json` 未跟踪

## R3 权限过滤（ACCEPTED，学习 OPEN）

- 场景：S2，`python3 -m src.ask "部署后 502 怎么排查" --user bob`（同题 alice 作对照）
- 开发目标：召回前按用户所在团队过滤；bob 看不到 alice 团队文档的任何内容（含标题、摘要）
- 学习目标：DP-R3-1 ACL 存哪（DEC-03）、DP-R3-2 未登记默认（DROPPED）、DP-R3-3 过滤在哪层（DEC-04）、DP-R3-4 身份从哪来（DEC-05）
- 产品作用：未授权资料不出现在答案与引用里；学习作用：训练「失败默认值」和「边界放哪」两类判断
- 工程反馈：alice/bob/carol 三跑对比 + 无权限文案 + trace 里的 `user`/`teams`/`acl_mismatch`
- 学习反馈：你预测「拒答」，实际「无可见资料」exit 3 —— 落空，已记 decisions.md（把模型拒答与无权限混为一谈）
- 口径：ACL 的 team（`ops`/`all`）是元数据字段，与正文里讲的「团队」概念无关；测试题不再用含 `team` 字样的题
- 验收 正常：alice 问 502 题仍拿到 ≥1 条可核对引用（R2 能力不退化）
- 验收 异常：bob 问 502 题返回「无可见资料」，不出现 `502` 任何 chunk 文本/标题/摘要；carol 问 502 题同样
- 验收 访客口径（DEC-06）：carol 读 `notice`（public）能正常回答，读 `permissions`（all）得「无可见资料」
- 验收 回归：R1 ingest 幂等、R2 拒答口径不变（`INDEX_VERSION 1→2` 后需重建索引再核引用）
- 非目标：不做 `src.search` 入口（R4）、不做重排/向量、不做真 RBAC 与登录、不改文档正文内容
- fixtures：`502`→ops、`permissions`→all、`runbook`→sre、`notice`→public（新增，测访客可见）
