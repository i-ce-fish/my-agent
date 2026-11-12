# 终局边界：企业知识库问答助手
## 项目

取课程《Agent 架构学习手册》企业知识库项目的最小核心链路。
不是全栈复刻；不接真实企业系统；数据用本地脱敏 fixtures。
课程参考：https://agent-handbook-1zy.pages.dev/

## 终端场景

### S1 文档入库 + 引用问答

- 输入：本地 Markdown 文档 + 用户问题。
- 正常：回答带 `doc_id#chunk_id` 引用，引用可核对。
- 异常：无依据时明确拒答；不编造。
- 命令（示意）：`python3 -m src.ask "部署后 502 怎么排查" --user alice`

### S2 混合检索 + 权限过滤

- 正常：精确词（502/错误码）与语义改写都能召回；结果可重排。
- 权限：召回前按用户/团队过滤；未授权文档不进入上下文。
- 异常：无权限时返回“无可见资料”，不泄露标题/摘要。
- 命令（示意）：`python3 -m src.search "502" --user alice`

### S3 Agentic RAG + 记忆

- 正常：意图路由、query rewrite、检索、切题评估、最多 2 次重试。
- 记忆：追问能消解指代；会话内有效。
- 异常：重试耗尽后说明失败；不无限循环。
- 命令（示意）：`python3 -m src.agent "总结 502 的排查步骤，再补充权限配置" --user alice`

### 交付外壳

- CLI + HTTP API；SSE 流式。
- trace JSONL：模型/工具/状态变化，带 `trace_id`。
- 20 题 eval：10 可答、5 不可答、5 引用定位。
- 简单 token 鉴权：401/403。
- README、architecture、10 分钟项目口述。

## 验收 rubric

- 行为：正常/异常/回归全过，旧场景不退化。
- 证据：命令、输出、trace、eval 可复现。
- 学习：我能复述数据流，并通过 1 问/3 问。
- 交付：clean checkout 后 `tests/scenarios/run_all.py` 通过。

## 非目标

- 不做 NestJS/前端/完整 RBAC。
- 不做 MongoDB/Elasticsearch/Neo4j/Milvus/RabbitMQ/Redis/MinIO/RustFS 的强制依赖。
- 不做 MinerU/多模态/语音/定时任务/多 Agent。
- 不接真实企业系统；不追求生产级并发。

## 能力地图

| 能力 | 课程参考 | 终端 |
|---|---|---|
| 文档入库、切分、引用 | 模块 03/09/11 | S1 |
| 混合检索、权限过滤 | 模块 03/09/11 | S2 |
| 记忆、Agentic RAG | 模块 04/05/11 | S3 |
| API/SSE、trace、eval | 模块 07/08/13 | 交付 |
