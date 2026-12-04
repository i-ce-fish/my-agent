# 证据日志

只记真实运行；格式：日期 / 需求或任务 / 命令 / 输出摘要 / 结论。
完整日志过长时放 `artifacts/`，这里只留关键片段和路径。密钥一律打码。

## 2026-11-07 协议迁移

- 变更：AGENTS.md 改为需求驱动双轨；旧阶段文档移入 `archive/`；建立需求池与当前任务卡。
- 业务证据：暂无；C0 将记录 S1/S2/S3 的现状失败。
- 结论：还没有可声称的功能进展；下一步是 C0 基线。

### 文档迁移检查

```text
$ git diff --check
（无输出，退出码 0）

$ python3 -m unittest discover -s tests -v
Ran 14 tests in 9.063s
OK
```

- 说明：14 项是旧回归测试，只证明文档迁移未碰坏现有代码；不代表终局场景可用。

## 2026-11-08 C0 现状基线（全部失败）

运行前预测：A（模块不存在）。实际一致。

```text
$ python3 -m src.ask "部署后 502 怎么排查" --user alice
/usr/bin/python3: No module named src.ask
[exit 1]

$ python3 -m src.search "502" --user alice
/usr/bin/python3: No module named src.search
[exit 1]

$ python3 -m src.agent "总结 502 的排查步骤，再补充权限配置" --user alice
/usr/bin/python3: No module named src.agent
[exit 1]

$ python3 tests/scenarios/run_all.py
python3: can't open file '/root/project/my-agent/tests/scenarios/run_all.py': [Errno 2] No such file or directory
[exit 2]
```

- 现状：`src/` 只有 `chat.py`、`structured.py`（流式对话 + 结构化输出）；无 loader/splitter/索引/检索/引用/权限/记忆；`tests/scenarios/` 不存在。
- 结论：S1/S2/S3 三个终端场景 **0 个可用**；旧 14 项测试只覆盖 chat/structured，不能计入终局证据。

## 2026-11-08 C0 学习验收（未过，记复习债）

- 复述题：为什么 R1/R2 排在 R3（权限）、R4（混合检索）之前？
- 你的回答：「1. 有数据是产生回答的前提，2. 有 id 是检验数据权限是否正确的前提」
- 判定：`LEARNING`。第 1 点方向对（无 chunk 则无答案可验证）；第 2 点错位：权限是 R3 的事，R2 先行的理由是**引用是可核对性的最小单位、也是后续 eval 的锚**。
- 场景题：只做 R1 时，用户看得见什么、还看不见什么？回答「能检索到 md 文档」→ 错：R1 只打印入库统计，没有检索命令（S2）、也没有问答（R2）。
- 处理：记入 `review.md`；R1 开工前先清 2 项复习，不假装掌握。
- 复核：2026-11-08 自测“先做 R3 时如何证明 alice 查不到是权限而非无索引”，回答“没有证据可以区分” → 正确，C0 顺序项升华 `PRACTICED`。
- 复核：2026-11-08 有界循环——“最大次数限制 + 日志状态区分” → 答对一半（有界、可观察），缺 duplicate 提前终止与 `stop_reason` 结构化字段；判 `PRACTICED`，残余盲点留给 R6。

## 2026-11-08 R1 文档入库（开发 VERIFIED，学习未过）

```text
$ python3 -m src.ingest docs/fixtures --user alice
[入库] 扫描 2 个 md 文件，user=alice
[入库] 变更 2 篇：新增 11 chunk，移除 0，总计 11 chunk
[入库] 索引：/root/project/my-agent/index.json
[exit 0]

$ python3 -m src.ingest docs/fixtures --user alice      # 重复执行
[入库] 扫描 2 个 md 文件，user=alice
[入库] 无变更，总计 11 chunk（重复执行不重复建索引）
[exit 0]

$ python3 -m src.ingest docs/nope --user alice          # 异常
[入库] 失败：目录不存在：docs/nope
[exit 1]

$ python3 -m src.ingest $tmp --user alice --index $tmp/index.json   # 目录含空文件
[入库] 变更 1 篇：新增 1 chunk，移除 0，总计 1 chunk
[入库] 跳过 empty.md：空文件
[exit 0]

$ python3 -m unittest discover -s tests
Ran 24 tests in 9.079s
OK
```

- chunk 可回查原文：`502#e6559e1dc8 L1-4`、`permissions#2d6ca802b3 L13-16` 等 11 条。
- 幂等键：`doc_id`=相对路径（稳定），`chunk_id`=chunk 正文 sha1 前 10 位（内容变才变）。
- 覆盖：正常入库 / 重复执行 / 目录不存在 / 空文件跳过 / 改一篇只重建该篇（单测）。

## 2026-11-09 R1 增量重建实验

只改 `502.md` 的“第二步：查上游健康”一段（3 秒→5 秒阈值），再跑 ingest：

```text
[入库] 变更 1 篇：新增 1 chunk，移除 1，总计 11 chunk
- 502#d305d34890 L13-16 ## 第二步：查上游健康
+ 502#44817d5848 L13-16 ## 第二步：查上游健康
```

- 结论：其余 10 个 chunk_id 原样不变，行号不变；切分边界是标题而非固定字符窗。
- 用途：证伪“改一段会让后续 chunk_id 全部平移”的假设。

## 2026-11-10 R1 学习验收（未过）

你的回答：按标题/400 字符切分；`chunk_id` 用“起止行号 + 内容前 10 字符”的 sha1；标题前不变、原标题必变、标题后看行号是否变化。

判定：`LEARNING`，未过。未答“5 句数据流 + 为什么 chunk_id 用内容哈希、doc_id 用路径”；场景题未给数字；且“标题后看行号”会把行号平移误判为内容变化。

实测（临时目录替换 `502.md` 第二步整段，替换后多 2 行）：

```text
[入库] 变更 1 篇：新增 1 chunk，移除 1，总计 6 chunk
- 502#d305d34890 L13-16 ## 第二步：查上游健康
+ 502#535947a944 L13-18 ## 第二步：检查上游健康
```

- 其余 5 个 chunk_id 不变；`L17-20→L19-22`、`L21-23→L23-25` 只改行号。
- 结论：`chunk_id` 不含行号，行号平移不触发重建；内容变才换 ID。

## 待记录

- R2 起：每个需求的正常/异常/回归证据。

## 2026-11-10 协议重做：双轨 → 需求驱动 + 决策前置

- 触发：我认为"开发和学习的隔断严重"，要求推翻重做 AGENTS.md 的学习方式。
- 诊断：不是"双轨"这个词的问题，是 DEC 发生在代码写完之后（DEC-01 挂着"待 L2 验收"），学习只能变成事后答题；`review.md` 里 9 项 `STALE` 已经积压到无人清理，说明旧考核机制空转。
- 改动：AGENTS.md 全量重写（137 行）；`review.md` 删除，新建 `decisions.md`（决策与翻案，≤30 行）；学习状态改 `NOT_STARTED / OPEN / DECIDED / TRANSFERRED`；R1 学习 `LEARNING → DECIDED`；DEC-01 状态同步。
- 新机制要点：每需求 1 个决策点（职责边界/失败模式/契约三选一，≥2 候选、代价不同、改起来贵）；给候选不给答案；判理由不判答案；分歧用 5 分钟最小实验；结论进 DEC 五字段。
- 验证（真实输出）：

```text
== 残留引用（排除 archive 与 evidence 历史） ==
AGENTS.md:49  ... 不提问卷、不记复习债 ...
AGENTS.md:87  ... 旧考核（L0–L3、STALE、复习债）作废 ...
current.md:6  ... 旧 L0–L3 / 复习债作废 ...
requirements.md:31 ... 旧学习考核作废 ...
decisions.md:4 ... 旧 L0–L3 考核与复习债作废 ...
== 行数 ==
137 AGENTS.md / 38 current.md / 12 decisions.md / 39 requirements.md
```

- 结论：残留 5 处全部是"作废声明"，无有效引用；`review.md` 已无链接指向（index.md 与 README 已改）。
- 未验证：新机制尚未在真实需求上跑过；R2 是第一次实战。

## 2026-11-10 R1 ACCEPTED（你回「r1通过」）

- 验收时刻复跑（临时索引 `/tmp/accept-index.json`，不污染仓库）：

```text
$ python3 -m src.ingest docs/fixtures --user alice --index /tmp/accept-index.json
[入库] 扫描 2 个 md 文件，user=alice
[入库] 变更 2 篇：新增 11 chunk，移除 0，总计 11 chunk
exit=0
$ （同上第二次）
[入库] 无变更，总计 11 chunk（重复执行不重复建索引）
exit=0
$ python3 -m unittest tests.test_ingest -v
Ran 10 tests in 0.013s
OK
```

- 注：环境无 pytest（`No module named pytest`），测试用标准库 unittest 跑，符合「标准库优先」。
- 结论：R1 开发 `ACCEPTED`，学习 `DECIDED`，M1 还差 R2。

## 2026-11-10 协议修订：废除「DP 必须绑定当前需求验收」

- 触发：我指出「有的决策点的验收并不在当前需求」，用当前 AC 当过滤器会把真决策砍掉。
- 改动：`AGENTS.md` §2/§4.1 的绑定验收改成「验证时点（本需求 AC / 后续 Rn + 信号）」；新增承接规则（后续需求清单里必须留一行）；`requirements.md` 决策点表列名改为「验证时点」。
- 重判：`DP-R2-2`（`TOP_K`）不是「绑不上」，而是「验证点在 R4」；状态 `DROPPED → OPEN`。

```text
$ grep -n "绑不上验收项\|绑定验收" AGENTS.md docs/learning/requirements.md
（无输出，退出码 1）
```

## 2026-11-11 R2 真实 CLI 证据（开发 VERIFIED）

你的预测：「打印 拒答」。实际：判**方向对、信息缺失**——拒答带原因、退出码 2、且拒答有两处产生点，预测没区分。

```text
$ python3 -m src.ask "公司年假有几天" --user alice          # 零命中
[拒答] 库里没有命中任何材料（引用：无）
exit=2

$ python3 -m src.ask "部署后 502 怎么排查" --user alice      # 正常
[答案] 部署后 502 排查：先确认问题边界……然后查网关日志……
[引用]
- 502#6fd2801f6e  502.md  L5-8
- 502#085d35fff5  502.md  L9-12
exit=0

$ python3 -m src.ask "502 是谁最先发现的" --user alice       # 有命中但答不了
[拒答] 模型判定材料不足（引用：无）
exit=2

$ python3 -m src.ingest docs/fixtures --user alice --index /tmp/r2-index.json   # 回归，跑两次
[入库] 变更 2 篇：新增 11 chunk，移除 0，总计 11 chunk
[入库] 无变更，总计 11 chunk（重复执行不重复建索引）
exit=0

$ python3 -m unittest discover -s tests
Ran 37 tests in 9.080s
OK
```

- 引用可回查（拿 index.json 反查，非模型自述）：
  `502#6fd2801f6e L5-8` = 「## 先确认问题边界  502 表示网关拿到了非法响应……」；
  `502#085d35fff5 L9-12` = 「## 第一步：查网关日志  在网关访问日志里搜索 upstream_status……」——两段原文都出现在答案里。
- trace：`cee88ad6aa44` status=answer，retrieved 3 条（score 6/3/3），citations 2 条，invalid_refs 空，latency 2596ms；`ef5e4d36d618` status=reject，retrieved 空、latency 0（零命中不调模型）。
- 结论：R2 三条验收全过；拒答分两支（检索失败 / 生成失败），原因文案不同，这是 R8 定位失败环节的锚。

## 2026-11-12 TOP_K 最小实验（你的「先用 1」被打掉）

你提出「TOP_K 先用 1，后续出现问题再调整」。你的预测：能跑，问题以后再说。我的预测：主验收命令会直接拒答——先写两边预测再跑。

```text
$ python3 -m experiments.topk_probe "部署后 502 怎么排查" 1 3
============ TOP_K=1  命中 1 条 ============
  进上下文: 502#e6559e1dc8  score=6  L1-4
  [答案] 拒答
  [引用] []
============ TOP_K=3  命中 3 条 ============
  进上下文: 502#e6559e1dc8  score=6  L1-4
  进上下文: 502#6fd2801f6e  score=3  L5-8
  进上下文: 502#085d35fff5  score=3  L9-12
  [答案] 部署后 502 排查：先确认问题边界——502 表示网关拿到了非法响应……
  [引用] ['502#6fd2801f6e', '502#085d35fff5']
```

- 我的预测成立，你的落空：`TOP_K=1` 只把标题段（L1-4，无正文要点）喂给模型，模型按「材料不足」拒答——**R2 的主验收命令自己就失败了**。
- 为什么"后续再调整"不成立：R2 没有 false-reject 验收，`TOP_K=1` 造成的拒答在 R2 里不会被任何验收项发现；你等的"出现问题"信号不存在。
- 实验文件：`experiments/topk_probe.py`（一次性，不改 `src/ask.py`）。

## 2026-11-12 TOP_K 依据收集 + 接口 500

- 库规模：`502.md` 6 段/449 字，`permissions.md` 5 段/315 字，共 11 段。
- 同题「部署后 502 怎么排查」命中 5 段，其中 4 段**同分（score=3）**；标题段 score=6。

```text
TOP_K= 1: 1 段, prompt 172 字 ≈ 86 tokens
TOP_K= 3: 3 段, prompt 385 字 ≈ 192 tokens
TOP_K= 5: 5 段, prompt 559 字 ≈ 279 tokens
TOP_K= 6/11: 仍 5 段, prompt 559 字（无第 6 段可进）
```

- 结论 1：「省 token」不成立——K=1 到 K=5 只差 ~193 tokens，成本差可忽略。
- 结论 2：截断点落在**同分群**里（4 段并列 score=3），K=3 切掉的不是弱证据，而是按 `doc_id` 排序随机胜出的正文段。
- 未验证：`TOP_K` 变大是否会让引用变散——连续 4 次请求（K=3/4/5/6）全部 `HTTP 500`，无法取证。之前 K=1、K=3 成功过，判断是上游抖动而非 K 造成。

```text
$ python3 -m experiments.topk_probe "部署后 502 怎么排查" 3 4 5
src.chat.ChatError: 接口返回 HTTP 500，请检查模型名或额度。
```

- 该假设（K 大 → 引用散）按 §4.7 只能标 `假设`，待接口恢复用同一命令证伪。

## 2026-11-15 R2 ACCEPTED 复核（未提交，等你核）

```text
$ python3 -m unittest discover -s tests
Ran 37 tests in 9.084s

OK
```

- 你原话选择：R2 通过，先不提交，等你再核。
- 状态变更只动文档：`R2 开发 READY → ACCEPTED`；学习仍 `OPEN`（DP-R2-1 理由未过，DEC-02 只到 `DECIDED`）。
- 未提交清单（commit 前勿丢）：`.env.example`、`AGENTS.md`（base_url 改 https 域名）、4 个 `docs/learning/*.md`、`experiments/topk_probe.py`。
- 遗留不可取证项：`TOP_K` 变大是否让引用变散，仍卡在上游 HTTP 500（见上一条）。

## 2026-11-15 R3 基线失败（权限过滤不存在）

```text
$ python3 -m src.ask "文档的 team 字段决定谁可以检索到它吗" --user bob
[答案] 是，文档的 team 字段决定谁可以检索到它（[]）。检索时也会先按团队过滤文档，未授权文档不进入上下文（[]）。
[引用]
- permissions#964f0eef33  permissions.md  L9-12
- permissions#6939c18a75  permissions.md  L5-8
```

- 失败点：bob 拿到全文 + 引用；`--user` 只写进 trace，`retrieve()` 完全不看 user。索引 `user` 字段是**入库人**（alice），不是文档 ACL。
- 顺带观察（不在 R3 范围，不改）：答案里的内联引用被渲染成 `（[]）`，硬一致性校验通过但空标记外露——R2 已 ACCEPTED，记为已知瑕疵。

## 2026-11-15 R3 实现后取证（权限过滤生效）

你的预测：`--user bob` 会打印「拒答」。实际：`[无可见资料]`，退出码 3 —— 预测落空，记 decisions.md。

```text
$ python3 -m src.ask "部署后 502 怎么排查" --user alice
[答案] 部署后 502 排查步骤：……（略）
[引用]
- 502#6fd2801f6e  502.md  L5-8
- 502#085d35fff5  502.md  L9-12
exit=0

$ python3 -m src.ask "部署后 502 怎么排查" --user bob
[无可见资料] 当前身份没有可见资料（引用：无）
exit=3

$ python3 -m src.ask "部署后 502 怎么排查" --user carol
[无可见资料] 当前身份没有可见资料（引用：无）
exit=3

$ python3 -m src.ask "公司年会在哪办" --user alice          # R2 回归：零命中仍拒答
[拒答] 库里没有命中任何材料（引用：无）
exit=2
```

权限矩阵（不联网、确定性，`search()` 直出）：

```text
alice  teams=['ops']        502 题: 可见 502×3  拦下 0
bob    teams=['all']        502 题: 可见 []     拦下 5
carol  teams=[]             502 题: 可见 []     拦下 5
dave   teams=['ops','sre']  发布题: 可见 runbook+502×2 拦下 0   ← 多团队取并集
```

第二层交叉校验（把索引里 502 的 team 副本篡改成 `all`，再用临时索引跑）：

```text
$ python3 -m src.ask "部署后 502 怎么排查" --user bob --index /tmp/index-tampered.json
[无可见资料] exit=3
trace: acl_dropped=[{ref: 502#e6559e1dc8, why: acl_deny}, ...]      ← 第一层放行，第二层拦下
$ python3 -m src.ask "部署后 502 怎么排查" --user alice --index /tmp/index-tampered.json
[无可见资料] exit=3
trace: acl_dropped=[{ref: 502#..., why: acl_mismatch}, ...]          ← 副本与真源失同步被抓到
```

只改 `acl.json`、不动正文（DEC-03 的故障口）：

```text
acl.json: 502 -> sre 后
$ python3 -m src.ingest docs/fixtures --user alice
[入库] 权限表变更：重写 1 篇的 chunk 元数据（chunk_id 不变）
$ python3 -m src.ask "部署后 502 怎么排查" --user alice
[无可见资料] exit=3                                                   ← 立刻失去权限，无残留
```

回归与变更面：

```text
$ python3 -m src.ingest docs/fixtures --user alice     # 首次重建 v2
[入库] 变更 3 篇：新增 15 chunk，移除 0，总计 15 chunk
$ python3 -m src.ingest docs/fixtures --user alice     # 幂等
[入库] 无变更，总计 15 chunk（重复执行不重复建索引）
$ python3 -m src.ask "部署后 502 怎么排查" --user alice # 旧 v1 索引直接用
[提问] 失败：索引版本不兼容，请删除后重建      exit=1
$ python3 -m unittest discover -s tests
Ran 56 tests in 9.098s  OK
```

- 引用证据未被打断：`502`/`permissions` 重建后 chunk_id 与 v1 索引逐条相同（脚本比对输出「引用证据保持一致」）。
- 已知残留：`bob` 问 runbook 题时，因 `permissions.md`（team=all）恰好有命中，结果是「拒答」而非「无可见资料」——这是有意的，避免从文案反推未授权文档是否存在。
- 未提交：`src/authz.py`、`tests/test_authz.py`、`docs/fixtures/{acl,users,runbook}`、`src/{ingest,ask}.py`、`tests/test_{ask,ingest}.py`、索引与文档更新。

## 2026-11-15 R3 ACCEPTED

- 你说「r3.」，我按“R3 通过”处理：开发 `VERIFIED → ACCEPTED`；学习仍 `OPEN`（DEC-03/04/05 理由部分通过，`TRANSFERRED` 要等换约束重做同类判断）。
- M2（R3+R4）还差 R4；R4 未进 READY，需要先细化的验收：Recall@K 口径、混合检索的判据（关键词 vs 向量 vs 重排各自的失效点）。

## 2026-11-17 拆 `all` / `public`（DEC-06）

```text
$ python3 -m src.ingest docs/fixtures --user alice
[入库] 扫描 4 个 md 文件，user=alice
[入库] 变更 1 篇：新增 3 chunk，移除 0，总计 18 chunk

$ python3 -m src.ask "本周值班怎么安排" --user carol      # public
[答案] 本周值班由基础设施组轮值。交接时间是每天上午十点。
[引用]
- notice#bbc32712ec  notice.md  L5-8
exit=0

$ python3 -m src.ask "权限按什么粒度授权" --user carol    # all，访客不可见
[无可见资料] 当前身份没有可见资料（引用：无）
exit=3

$ python3 -m src.ask "权限按什么粒度授权" --user bob      # all，已登记可见
[答案] 权限按团队授权。
[引用]
- permissions#6939c18a75  permissions.md  L5-8
exit=0
```

4 身份 × 3 题矩阵（`known` 为真才吃 `all`）：

```text
alice known=True  teams=['ops']         502→answer 权限题→answer 值班题→answer(拦1)
bob   known=True  teams=['all']         502→deny   权限题→answer 值班题→answer
carol known=False teams=[]              502→deny   权限题→deny   值班题→answer
dave  known=True  teams=['ops','sre']   502→answer 权限题→answer 值班题→answer
```

```text
$ python3 -m unittest discover -s tests
Ran 61 tests in 9.099s  OK
```

- 已知残留（R2 遗留，未修）：bob 的答案里出现 `（[]）`——模型自带的方括号引用未被 `CITATION_RE` 匹配，`strip_citation_marks` 只清掉圆括号对。
- R3 状态：`ACCEPTED → VERIFIED`，等你复认后再改回。

## 2026-11-17 R4 基线：语义改写召回失败 + 无 embedding 端点

同一句换个说法、不给原文词，现状（纯关键词 + 中文二元组）的召回：

```text
✗ 服务器那边出错了但机器没死      期望=502     实际=['notice']       分数=[1]
✗ 怎么知道该不该退版本           期望=runbook  实际=[]              分数=[]
✗ 新功能先给一小部分人用的节奏     期望=runbook  实际=['502']         分数=[1]
✓ 半夜会不会停服务              期望=notice   实际=['notice']
✓ 改谁能看哪些文件要走什么流程     期望=permissions 实际=['permissions','runbook']
✓ 收到异常响应时按什么顺序看      期望=502     实际=['502']
✗ 上线前要准备哪些东西           期望=runbook  实际=[]
```

- 硬改写集 Recall@3 = **3/7**（2026-11-17 复核更正：原文写 4/7 是我数错，三个 ✗ 就是三条漏）。对照：含原文词的简单改写 10/10（`灰度发布放多少流量` 之类），说明**不是"改写就一定失败"，而是"没有共享二元组时失败"**。
- 两个失败是零命中（`怎么知道该不该退版本`、`上线前要准备哪些东西`），一个是命中了错文档。

embedding 端点探测（3 个模型名全 404，说明该网关未开 `/embeddings`）：

```text
base_url: https://wb.api.binyu.org/v1 | model: deepseek-v4.1-flash
  deepseek-v4.1-flash:      HTTP 404 {"error":{"message":"not found"}}
  text-embedding-3-small:   HTTP 404
  bge-m3:                   HTTP 404
```

- 因此「纯向量 / 词法+向量混合」当前不可行，除非换网关或自建 embedding（属基础设施变更，需你批准）。
- 仅探测 3 个模型名，若该网关有别的 embedding 模型名，此结论作废——标 `假设`。

## 2026-11-17 评估 147 自建 embedding 服务（未登录 147，只有可离线核实的事实）

```text
BAAI/bge-small-zh-v1.5 config: hidden_size=512 layers=4 vocab=21128 max_pos=512
HF 元数据: downloads(30d)=2556216 likes=174 lastModified=2023-10-12
权重: pytorch_model.bin ≈96MB（fp32，约 24M 参数）
PyPI: torch 默认 wheel 3.8GB（含 CUDA；CPU-only 版本体积未测）、numpy 94MB、
      onnxruntime 167MB、sentence-transformers 1MB
```

- 未能核实（需要 147 的登录方式）：python 版本、pip/HF 连通性、磁盘余量、CPU 核数、端口占用、防火墙。
- 已知数据流变化：chunk 正文会离开 10.0.0.180 发往 147；R3 的 ACL（ops/all/sre/public）在服务端不存在，147 上能看到全部正文。

## 2026-11-17 本机装模型 + 四种排序对比（支撑 DP-R4-2）

装依赖（系统原本无 pip）：

```text
apt-get install python3-pip → pip 24.0
pip install torch --index-url https://download.pytorch.org/whl/cpu → torch 2.15.0+cpu
pip install sentence-transformers → 6.3.0（transformers 5.23.0 / tokenizers 0.23.3）
坑：idna 3.6 是 debian 装的、无 RECORD，需先 `pip install --ignore-installed idna`
```

模型基准（`experiments/vector_probe.py`，BAAI/bge-small-zh-v1.5，CPU）：

```text
dim 512 | 首次加载 12.6s（含 96MB 下载；二次加载明显更快）
单条编码 23–35ms | 18 条批量 268ms | 峰值 RSS 535MB
cos(部署后 502 怎么排查, 服务器那边出错了但机器没死) = 0.439
cos(502, 504) = 0.792        ← 错误码近乎同义，向量的天然弱项
```

四种排序在标注题集上的 Recall@3 / top1（doc 级，`dave` 视角可看全部 4 篇 18 chunk）：

```text
=== 简单 10 题 ===
  词法            Recall@3 10/10  top1 9/10
  向量            Recall@3 10/10  top1 9/10
  RRF(k=60)     Recall@3 10/10  top1 9/10
  加权(0.5/0.5)   Recall@3 10/10  top1 9/10

=== 硬改写 7 题 ===
  词法            Recall@3 3/7   top1 3/7
  向量            Recall@3 7/7   top1 6/7
  RRF(k=60)     Recall@3 7/7   top1 5/7
  加权(0.5/0.5)   Recall@3 7/7   top1 6/7

=== 合计 17 题 ===
  词法            Recall@3 13/17 top1 12/17
  向量            Recall@3 17/17 top1 15/17
  RRF(k=60)     Recall@3 17/17 top1 14/17
  加权(0.5/0.5)   Recall@3 17/17 top1 15/17
```

- 向量单独用就已经 7/7；叠加词法（RRF）反而 top1 掉到 5/7（融合把弱排序拉进前面）。
- 覆盖缺口：库里没有 `504` 这类“近义错误码”文档，词法唯一的护城河场景**当前题集测不到**。
- 样本量小（17 题、4 篇 18 chunk），结论只在“这个库”成立。

## 2026-11-18 R4 chunk 级召回（DEC-07..10 落地）

基线与实现都用 `experiments/eval_chunk_recall.py`（走真实 `src.retrieval` / `src.rerank`），
gold 在 `tests/scenarios/recall_eval.json`（可接受 chunk 集合，任一命中即算）。

改动前（chunk 级，dave 视角 18 chunk，K=3）：

```text
=== 简单 10 题 ===   词法 10/10 top1 4/10   向量 10/10 top1 6/10   RRF 10/10 top1 4/10
=== 硬改写 7 题 ===   词法 3/7  top1 3/7    向量 7/7  top1 5/7    RRF 7/7  top1 4/7
  h2「怎么知道该不该退版本」top3=[]   h7「上线前要准备哪些东西」top3=[]   ← chunk 级是空列表
```

改动后：

```text
granularity=chunk  K=3  viewer=dave  chunks=18  model={'model': 'BAAI/bge-small-zh-v1.5', 'dim': 512}
=== 简单 10 题 ===   词法 10/10 top1 4/10   向量 10/10 top1 6/10   RRF 10/10 top1 5/10   RRF+重排 10/10 top1 8/10
=== 硬改写 7 题 ===   词法 3/7  top1 3/7    向量 7/7  top1 5/7    RRF 7/7  top1 4/7    RRF+重排 7/7 top1 6/7
=== 合计 17 题 ===   词法 13/17 top1 7/17  向量 17/17 top1 11/17 RRF 17/17 top1 9/17  RRF+重排 17/17 top1 14/17
```

验收 正常：硬改写 chunk 级 Recall@3 **3/7 → 7/7**（目标 ≥6/7）；简单 10 题 **10/10 不退化**。

CLI 正常样例（`python3 -m src.search "服务器那边出错了但机器没死" --user alice`）：

```text
[通道] 词法 1 条 / 向量 14 条 / RRF(k=60) 候选 8 条  耗时 词法 0ms 索引向量 0ms 查询编码 5925ms 相似度 0ms
[重排] 已应用 LLM 打分重排，耗时 2695ms
[1] 502#e6559e1dc8  502.md  L1-4   词法#- 向量#6  RRF 0.0152   ← 标题块被重排推到第一
[2] 502#6fd2801f6e  502.md  L5-8   词法#- 向量#1  RRF 0.0164   ← gold
[3] 502#085d35fff5  502.md  L9-12  词法#- 向量#3  RRF 0.0159
```

异常样例：

```text
$ python3 -m src.search "怎么知道该不该退版本" --user bob      # sre 文档对 bob 不可见
[1] permissions#4d6e965fda  [2] permissions#2d6ca802b3  [3] notice#018b81c354   ← 无任何 runbook 命中
$ SENTENCE_TRANSFORMERS_HOME=/tmp/no-models HF_HUB_OFFLINE=1 python3 -m src.search "停机窗口是几点" --user alice --no-rerank
[通道] 词法 1 条 / 向量 0 条 / RRF(k=60) 候选 1 条
[降级] embed_degraded：向量模型不可用，本次仅词法召回
[1] notice#018b81c354  notice.md  L9-11  词法#1 向量#-  词法分 3.0000
```

回归：`python3 -m unittest discover -s tests -q` → **75 tests OK**（原 61 + 新增 14）；R2 引用可核对
（`502#6fd2801f6e` / `502#085d35fff5`）、零命中仍「拒答」exit=2；R1 二次入库「无变更」且 `embed` 元数据稳定。

延迟（单进程）：首次查询含模型加载 5.9–6.6s；同进程后续查询 ~20ms；LLM 重排 2.7–4.8s/查询。
`index.json` 314KB（18 chunk × 512 float）。

已知缺陷（记 R8 观察项，不在 R4 修）：LLM 重排会偏好标题块，h1 场景把 `502#e6559e1dc8`
（标题）排到第一、gold 掉到第二；Recall@3 不受影响，top1 受损。

## 2026-11-18 R4 收口时暴露的两个缺口（记 R6 承接，不在 R4 修）

1. **向量通道让「零命中」消失**（`python3 -m src.search "公司年会在哪办" --user alice`）：

```text
[通道] 词法 0 条 / 向量 14 条 / RRF(k=60) 候选 8 条
[1] notice#c589e953c9  [2] notice#bbc32712ec  [3] notice#018b81c354    ← 库里根本没有「年会」
```

   向量永远返回 top-N，RRF 融合后 `src.search` 永不返回空；缺「相关性门槛」这个参数，
   按 §4.7 要先定业务依据（宁缺 vs 宁多），R4 清单已锁定，故推迟。

2. **提问侧仍是纯词法**（`python3 -m src.ask "怎么知道该不该退版本" --user dave`）：

```text
[拒答] 库里没有命中任何材料（引用：无）   exit=2
```

   R4 验收只覆盖检索入口 `src.search`，用户提问路径未接混合检索 → 产品作用「不用猜对原文词」尚未在 ask 上线。
   你 2026-11-18 决定：不接，按现验收 ACCEPT，接入留 R6。

## 2026-11-24 R5 会话记忆 + 指代消解（E：补 502 兜底语料后跑通）

先暴露的缺陷（未加语料前）：AC 正常的 gold 标错段。`502.md` 末段「回归验证」答的是
「修好后怎么确认」，而问句「那如果还是不行呢」在库里没有依据；把 502 全文 6 段直接喂模型仍 `拒答`，
换问句「那修好之后怎么确认没问题」立刻产出 `（502#b7912ee52b）` 合法引用 → 链路没坏，gold 错。

语料变更（你 11-24 选 E）：`docs/fixtures/502.md` 新增「三步仍然失败：先取证再升级」（L21-24，chunk `502#c535ea41fd`）。
第一版措辞含「检查/慢请求堆栈」，把简单题 `e5「上线前要检查哪些东西」` 的词法 top3 挤成 3 个 502 chunk，
**简单 10 题词法 10/10 → 9/10**；收紧措辞（去掉「检查」等泛词，语义不变）后恢复 10/10。

入库幂等（R1）：`python3 -m src.ingest docs/fixtures --user alice`

```text
[入库] 变更 1 篇：新增 1 chunk，移除 0，总计 19 chunk
[入库] 计算 1 个 chunk 的向量（BAAI/bge-small-zh-v1.5）      ← 旧 18 chunk 不重算
再次执行：[入库] 无变更，总计 19 chunk（重复执行不重复建索引）
```

验收 正常（`TOP_K` 由 3 调为 5，依据见 PARAM-01）：

```text
$ python3 -m src.ask "部署后 502 怎么排查" --user alice --session demo7
[引用] 502#6fd2801f6e L5-8 · 502#085d35fff5 L9-12 · 502#d305d34890 L13-16 · 502#c535ea41fd L21-24
exit=0
$ python3 -m src.ask "那如果还是不行呢" --user alice --session demo7
[答案] 三步都做完仍返回 502 时，先取证再升级：导出故障时段的网关访问日志与 upstream_addr 列表…升级给值班 SRE…
[引用] 502#c535ea41fd 502.md L21-24
[改写] 502 排查三步后仍失败该怎么处理
exit=0
trace：resolved_query=502 排查三步后仍失败该怎么处理  rewrite_degraded=false
       retrieved 第 1 名 = 502#c535ea41fd（score 5）  citations=[502#c535ea41fd]
```

验收 异常①（轮1 拒答后追问仍拒答，不编造）：

```text
$ python3 -m src.ask "公司年会在哪办" --user alice --session demo6        → [拒答] 库里没有命中任何材料  exit=2
$ python3 -m src.ask "那具体在哪个会议室" --user alice --session demo6    → [拒答] 库里没有命中任何材料  exit=2
                                                                            [改写] 公司年会具体在哪个会议室
```

验收 异常②（bob 复用 alice 的 session）：

```text
$ python3 -m src.ask "那如果还是不行呢" --user bob --session demo7
[无可见资料] 当前身份没有可见资料（引用：无）
[会话] demo7 的使用者与历史不符，按新会话处理且不写入历史
exit=3
$ python3 -c "import json;d=json.load(open('sessions/demo7.json'));print(d['user'],[t['q'] for t in d['turns']])"
alice ['部署后 502 怎么排查', '那如果还是不行呢']        ← 首版会覆盖 alice 历史，已修
```

验收 异常③（模型侧超时 → 改写降级原句；`experiments/stub_model.py` 本地假模型，改写延迟 5s > 3s 超时）：

```text
$ python3 -m src.ask "那如果还是不行呢" --user alice --session demo8 --env /tmp/stub.env
[改写] 那如果还是不行呢（降级：rewrite_degraded）        exit=0   real 5.1s
trace：resolved_query=那如果还是不行呢  rewrite_degraded=true  status=answer
```

回归：`python3 -m unittest discover -s tests -q` → **92 tests OK**（原 75 + 新增 17，`tests/test_memory.py`）。
R2 单轮 `引用 4 条 + exit=0`、零命中 `拒答 exit=2`；R3 bob 查 502 → `无可见资料 exit=3`。

R4 eval（19 chunk，`python3 -m experiments.eval_chunk_recall`）：

```text
=== 简单 10 题 ===  词法 10/10 t1 4/10  向量 10/10 t1 6/10  RRF 10/10 t1 5/10  重排 10/10 t1 8/10
=== 硬改写 7 题 === 词法 3/7  t1 3/7    向量 7/7  t1 4/7    RRF 7/7  t1 4/7    重排 7/7  t1 6/7
=== 合计 17 题 ===  词法 13/17 t1 7/17  向量 17/17 t1 10/17 RRF 17/17 t1 9/17   重排 17/17 t1 15/17
```

对比 R4（18 chunk）：Recall@3 四路全平（13/17、17/17、17/17、17/17）；top1 向量 11→10（硬改写 h
类 1 例被新 chunk 以 0.003 分差反超）、RRF 9→9、重排 14→15（+1）。已知副作用记 R8。

顺带修掉：`chat_completion` 只捕获 `URLError/HTTPError`，模型读超时抛裸 `TimeoutError` 会让整条命令崩
（eval 首轮就此中断）；现统一收敛为 `ChatError`，重排随之走 `rerank_degraded`。

### 2026-11-24 补：AC 正常改 top5 判定后复跑

你决定「`TOP_K=5` + 验收口径同步改 top5」：判定范围与送进模型的条数一致，不再用 top3。
新会话复跑（`demo9`，两轮均 exit=0）：

```text
$ python3 -m src.ask "那如果还是不行呢" --user alice --session demo9
[改写] 502 按三步排查后仍无法定位怎么办
[引用] 502#c535ea41fd  502.md  L21-24

trace：resolved_query=502 按三步排查后仍无法定位怎么办  rewrite_degraded=False
       top5 = [502#e6559e1dc8, 502#c535ea41fd, 502#6fd2801f6e, 502#085d35fff5, 502#d305d34890]
       gold 名次 = 2   status=answer   citations=[502#c535ea41fd]
```

注：同一问句两次改写措辞不同（`502 排查三步后仍失败该怎么处理` / `502 按三步排查后仍无法定位怎么办`），
gold 名次随之在 1–2 名间浮动、但两次都在 top5 内——这正是 `TOP_K=5` 与 top5 口径要对齐的原因。

## 2026-11-24 R5 收口

你复认 `ACCEPTED`。两轮 AC（`demo9`，判定 top5）、异常①②③（`demo6` / `demo7` / `demo8` 假模型）、回归（92 单测、R1 幂等、R2/R3 CLI、R4 eval 四路 Recall@3 全平）均已实跑。
**S3 未通过**：M3 需要 R5+R6 都 ACCEPTED，你决定 R6 先不开；已知缺口仍挂着——ask 只走词法（R4 缺口 2）、缺相关性门槛（R4 缺口 1）。

## 2026-11-27 R6 开卡 + DP-R6-1/2 决策

基线失败（实跑）：h1「服务器那边出错了但机器没死」——`src.search`（混合）gold `502#6fd2801f6e` 排第 2；`src.ask`（纯词法）`[拒答] 模型判定材料不足`。R2 false-reject 盲区首次 CLI 可观测。

实测（判定 DP-R6-2 用）：h1 可见池 15、词法全池 1（唯一命中为 `notice#018b81c354` 误命中）——缺的相关文档在向量通道，扩 TOP_K 是空操作。

决策：DP-R6-1 → DEC-15（LLM judge，同接口温度 0，1-5 分，降级放行；决策模型探索结论：不可行，缺 pairwise 标注）。DP-R6-2 → DEC-16（按因三分支，第 2 支换通道不扩 K）。计划门 5 项 DP 已锁定进 requirements.md。

## 2026-11-28 R6 五项决策点全部 DECIDED

- DP-R6-1 → DEC-15：LLM judge（同接口、温度 0、三维度打分、不可用则放行并记 `judge_degraded`）；「决策模型是否更好」探索结论：不可行（缺 pairwise 标注、无校验闭环），不进实现。
- DP-R6-2 → DEC-16：重试按失败原因分三支——相关性不足→rewrite；通道空手→换通道（扩 TOP_K 实测否决：h1 词法全池仅 1 条误命中）；权限/语料不足→直接拒答不进循环。
- DP-R6-3 → DEC-17：ask 判定范围=重排后 top5（判定范围=实际输出的条数，同 R5 判据）；R5 口径由「RRF 后」修订为「重排后」，demo9 实现期重验。
- DP-R6-4 → DEC-18：不设数值分数线，judge 直出「足够/不足」判定；无拟合参数，①② 过拟合矛盾消失；false-reject 交 R8。
- DP-R6-5 → DEC-19：耗尽拒答+说明原因（区分无命中与命中但不足），不给低置信回答；正确性优先于相关性。

## 2026-11-28 R6 实现 + 验收

实现（DEC-15..19）：新增 `src/judge.py`（独立评估调用，三分只进 trace，判定=足够/不足，失败放行记 `judge_degraded`）；`src/ask.py` 的 `answer_question` 增加 R6 链路（embed/judge_complete/rerank_complete/rephrase 四个注入参数，缺省走原词法路径——92 个旧单测零改动）；`src/retrieval.py` 增加 `mode="vector"` 换通道出口与 `meta.acl_blocked`（词法命中被权限拦下的条数）；`experiments/stub_model.py` 扩展 judge/重排桩。

验收 正常（真实模型）：
- h1「服务器那边出错了但机器没死」：基线拒答 → 现回答，gold 502#6fd2801f6e 引用第 1，exit=0，judge=足够，无重试。

验收 异常（真实模型 + stub）：
- 无依据题「公司年会在哪办」：[重试1] 换检索通道 vector → [重试2] 改写重检 → [拒答] 材料不足（重试 2 次后仍不足），exit=2。
- judge 超时 10s（stub --judge-delay 10）：降级放行正常作答，trace judge_degraded=true，exit=0。
- bob 复用 alice session demo10：[无可见资料] exit=3，按新会话处理不写入历史。← 首跑发现回归：R6 链路丢失「有命中被权限拦下」信号，bob 场景误报「材料不足 exit=2」且空转重试 2 次；修法=meta.acl_blocked + 分支③直接 deny，已补单测 test_acl_blocked_hit_reports_deny_without_retries。

验收 回归：101 单测全绿（92 旧 + 9 新）；R4 eval 四路与 11-18 完全一致（简单 10/10×4，硬 词法 3/7、向量/RRF/重排 7/7，总 词法 13/17、其余 17/17）；R5 demo10 两轮 exit=0，轮2 重排后 top5 含 gold 502#c535ea41fd（排第 1）——DEC-17 口径重验通过。

待 R8 承接：judge 直出判定的 false-reject 真实比例（DEC-18 重审条件）；重排偏好标题块是否保留（DEC-10 注记）。

## 2026-12-02 R6 收口

你复认 `ACCEPTED`（仅文档状态变更，无代码改动）。**S3/M3 通过**（M3=R5+R6）；R4 两缺口（ask 混合检索、相关性门槛）随之收口。
学习状态：DP-R6-1..5 全 `DECIDED`，未到 `TRANSFERRED`（需换约束重考）；R5/R4 遗留的待重考项不变。
下一步：R7（API/SSE）或 R8（eval）开卡，由你定；R8 READY 时清单须承接 DP-R6-4 false-reject 验证行 + DEC-10 标题块注记。

## 2026-12-03 R7 开卡 + 决策 + 实现 + 验收

基线（实跑）：`curl 127.0.0.1:8000/ask` 连接拒绝 exit 7，`src/` 无 HTTP 模块。

决策：DP-R7-1 → DEC-20（401/403 直接拒；理由部分成立：缺「HTTP 语义层可观察」判据）。DP-R7-2 → DEC-21（`data:` JSON 带 `type`；`error` 为终止帧不用 `done` 收尾；理由成立，与 DEC-19 一脉）。DP-R7-3 → DEC-22（新增独立 `chat_completion_stream`，非流式不动；理由部分成立：漏漂移代价，硬约束=共用请求构造薄层 `_build_chat_request` + ChatError 语义对齐）。DP-R7-4 → DEC-23（只暴露 `POST /ask`；理由部分成立：漏「契约面最小」判据；长问题 356 字实测走 body 正常）。

实现：新增 `src/serve.py`（stdlib ThreadingHTTPServer；ServerDeps 注入可测；帧协议 DEC-21）；`src/ask.py` 加 `_build_chat_request` 薄层 + `chat_completion_stream` 生成器（DEC-22），`answer_question`/`_answer_with_hits` 加可选 `complete_stream`/`on_delta` 钩子（缺省 None 原路径零改动）；新增 `tests/test_serve.py` 9 例（mock 链路不触网）。

验收 正常（真实模型，`curl -N`）：delta×6 → ref×4（502#6fd2801f6e 等全段）→ done，curl exit 0，连接正常关闭；356 字长问题正常作答。

验收 异常（真实模型）：无 token → 401 `{"error":"缺少 Authorization: Bearer token"}`；错 token → 403；无依据题「公司年会在哪办」→ 单帧 `{"type":"error","reason":"检索到的材料不足以回答该问题（重试 2 次后仍不足）","status":"reject"}`，无 done，curl exit 0。模型中途失败场景由单测 `test_model_error_mid_stream_is_terminal_error` 覆盖（delta→error，reason 含「不完整」）。

验收 回归：110 单测全绿（101 旧 + 9 新）；CLI `src.ask` 输出与 exit 码不变；服务请求写 trace 正常。

实现期发现并修复：① 流结束后 keep-alive 连接不关闭，客户端空等超时（修：`close_connection=True`）；② 模型侧空增量帧刷屏（修：on_delta 过滤空串）。

### 2026-12-03 补：联调测试（服务 + 真实模型端到端）

正常：多轮 SSE（session it1）轮1 delta→ref×4→done；轮2 指代追问命中兜底段 `502#c535ea41fd`→done。异常全过：无 token 401、错 token 403、缺 user 400、无依据题 error 终止帧（reject）、bob 复用 alice 会话 error 帧 `当前身份没有可见资料`（deny）。回归：服务端会话落盘正确（it1=alice 两轮）；110 单测 OK；CLI 输出与 exit=0 不变。

## 2026-12-03 R7 ACCEPTED

你复认「R7 通过」（仅文档状态变更，无代码改动）。开发 `VERIFIED → ACCEPTED`，学习 `DECIDED`（DEC-20..23，DEC-21 理由成立）。
**M4 还差 R8**；下一步开 R8 卡，READY 时清单须承接 DP-R6-4 false-reject 验证行 + DEC-10 标题块注记。

## 2026-12-03 R8 开卡 + 决策 + 实现 + 验收

基线（实跑）：`python3 -m experiments.eval_qa` → `No module named experiments.eval_qa` exit=1；此前只有检索层 17 题 eval，问答链路无评测。

决策：DP-R8-1 → DEC-24（真实模型；理由缺「浮动/抖动如何兜」，不计通过）；DP-R8-2 → DEC-25（judge 分解式判定 + 程序回验；理由成立）；DP-R8-3 → DEC-26（全新造 20 题，场景收缩到现有语料；时效性/错误信息你明确不做）；DP-R8-4 → DEC-27（双层判定；理由过泛，不计通过）；DP-R8-5 → DEC-28 + PARAM-09（按题类分设门槛，依据=后果排序）。DP-R8-6/7 按承接行落实进报告。

实现：新增 `experiments/eval_qa.py`（真实链路 + trace）、`tests/scenarios/qa_eval.json`（20 题）、`tests/test_eval_qa.py`（14 例离线判定测试）；`src/ask.write_trace` 改为返回记录（调用点行为不变）；`.gitignore` 加 `artifacts/`。

验收 正常（真实模型，全量 20 题，328s，报告 `artifacts/eval_qa.json`）：

```text
可答 通过 10 / 有效 10（fail 0，无法判定 0）
不可答 通过 5 / 有效 5（u1–u4 reject，u5 bob=deny）
引用定位 通过 5 / 有效 5；检索命中 5/5  引用命中 5/5  top1 标题块 0 题
false-reject（可答题被拒）：无
门槛：通过
```

判分不靠模型自述：a1–a10 的事实清单由 judge 拆条、程序逐条回验（a1 拆 9 条、a6/a5/a10 各 3 条）。

验收 异常（坏 base_url 注入 `/tmp/bad.env`）：

```text
[a2] answerable 不通过 status=error 原因：单题执行失败：连不上接口：[Errno 111] Connection refused
[c1] citation   不通过 status=error 原因：同上
门槛：不通过 …    eval exit=1
```

- 单题失败不中断，报告照常产出。
- 核查器不可用 → `{'verdict': 'undetermined', 'why': '核查器不可用：接口 8s 内没有返回'}`，不占通过名额（DEC-25）。

判分有效性反证（真实模型，编造答案必须以具体理由判失败）：

```text
编造答案 → {'verdict': 'fail', 'why': '事实1「数据库连接池最大连接数是 100」没有依据；事实2「连接数超过最大连接数就会排队」没有依据；
judge 判定逻辑不充分：材料仅说明发布前需确认数据库连接池有空闲，未提供最大连接数或超过后排队的信息，无法支撑答案。', 'facts': 2}
```

验收 回归：

```text
$ python3 -m unittest discover -s tests -q
Ran 124 tests in 20.114s
OK                       ← 110 旧 + 14 新

$ python3 -m src.ask "部署后 502 怎么排查" --user alice   → [答案] + [引用]，exit=0
$ python3 -m src.ask "公司年会在哪办" --user alice         → [拒答] 检索到的材料不足（重试 2 次）exit=2
$ python3 -m src.ask "部署后 502 怎么排查" --user bob      → [无可见资料] exit=3

$ python3 -m experiments.eval_chunk_recall   （19 chunk，K=3，dave）
  简单 10 题  词法 10/10 向量 10/10 RRF 10/10 重排 10/10
  硬改写 7 题 词法 3/7  向量 7/7   RRF 7/7   重排 7/7
  合计 17 题  词法 13/17 向量 17/17 RRF 17/17 重排 17/17
```

- Recall@3 四路与 11-18 完全一致；重排 top1 简单 8/10→7/10、硬 6/7→5/7，属重排非确定性浮动（本次改动不触碰检索与重排）。
- 观察（承接 DP-R8-7）：5 道引用定位题 top1 均非标题块，DEC-10 标题块偏好在这批题上未复现；不据此外推为「缺陷已消失」。

### 2026-12-03 R8 第二轮全量复跑（稳定性对比）

同一题集、同一代码、真实模型再跑一遍（报告 `artifacts/eval_qa_run2.json`，trace `artifacts/eval_qa_trace_run2.jsonl`）：

```text
可答 通过 10 / 有效 10   不可答 通过 5 / 有效 5   引用定位 通过 5 / 有效 5（检索 5/5、引用 5/5）
门槛：通过   exit=0   用时 275s（轮1 328s）
```

两轮逐题比对：

```text
判定（pass/fail/无法判定）  20/20 完全一致
答案引用（citations）        19/20 一致；a6 轮1 引 3 条（含 permissions#2d6ca802b3）、轮2 只引 gold 1 条
重排后 top5                 6/20 一致，13/20 顺序或成员变动
事实条数（judge 拆条粗细分） a2 1→2、a8 2→3、a9 2→5，其余不变
u2 重试轨迹                 轮1 [none, rewrite]；轮2 [rewrite, rewrite]（改写措辞也不同）
```

- 结论 1：**判定层稳定，排序层不稳定**。两轮所有题的通过/不通过结论没变，变的是重排名次、引用条数与事实拆条粒度——这正是 DEC-24 记录过的浮动代价，也是 DEC-28 用「按题类判定、不看总分」而不看单次排序的原因。
- 结论 2：浮动没有被误判成退化。a6 引用从 3 条变 1 条，gold 两轮都在；若按「引用条数」设判据会误报，按「gold 是否命中」才稳定。
- 未验证：轮次只有两轮，无法给出浮动区间；要量化需要 ≥5 轮，属新需求（不在 R8 AC 内）。

### 2026-12-04 R8 复认 ACCEPTED → M4 通过

你复认 R8 `ACCEPTED`：20 题端到端 eval 两轮全量门槛通过（2026-12-03 证据）、异常与回归全过、决策全 DECIDED。
状态变更：R8 `VERIFIED → ACCEPTED`；M4 = R7+R8 通过，S1/S2/S3 与 M1–M4 全部收口。
剩余交付项（north-star 交付外壳）：README、architecture 口述、10 分钟项目口述；R6/R7/R8 代码未提交，是否提交及拆分由你定。
