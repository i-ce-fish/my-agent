# 第二阶段：任务信息结构化提取

## 阶段总结

v0.1 骨架的一部分：从任务描述提取 `title` 和 `priority`，以 prompt 加本地校验提供 JSON；不保存任务。工程已验证，部分知识已验收，其余收尾按用户要求暂缓，不阻塞主线。

## 实现与验证

- 2026-11-02：新增 `src/structured.py`、`tests/test_structured.py`，复用配置加载；非流式输出经校验后才交给调用方，不自动重试。
- 真实调用：指定高优先级得到“高”，未指定得到“中”，无效 Token 返回 HTTP 401。14 项本地测试通过；旧流式模块仍有资源关闭警告。
- 冲突 Schema 探测未约束模型输出，接口接受参数不等于支持严格 Structured Outputs。

## 知识点

| 名称 | 状态 | 代码位置 | 验收依据或盲点 |
| --- | --- | --- | --- |
| prompt、JSON mode 与严格 Schema 的边界 | LEARNING | `src/structured.py:TASK_SCHEMA`、`SYSTEM_PROMPT` | 反代忽略 response_format；尚未完成 REVIEW |
| 本地校验与语义边界 | MASTERED | `src/structured.py:parse_task` | 独立识别“原文低、输出高”仍可通过字段校验 |
| 完成状态、拒绝与输出时机 | PRACTICED | `src/structured.py:extract_task`、`main` | length 场景题通过；固定 stop 不能证明上游未截断，待复核 |
| 固定样本与泛化验证 | MASTERED | 未实现评测代码 | 独立提出批量统计通过率与新数据测试；已补充独立测试集不参与调参 |
| 超时诊断与有限重试 | PRACTICED | `src/structured.py:extract_task` | 能识别客户端与中转超时、重复生成风险；总时间预算已讨论，未实现重试 |

## 关键证据与限制

- 对应部署记录的 DeeperSeeker `afe8d266d2ba`：网页分支不转发 response_format 等生成参数，system 被拼入文本；普通非流式响应固定填写 stop，未映射上游截断原因。不能假定原生角色优先级或严格 Schema 保证。
- 源码依据：[app.py](https://github.com/AmanCode22/deeperseeker/blob/afe8d266d2ba/app.py)、[plugin_helper.py](https://github.com/AmanCode22/deeperseeker/blob/afe8d266d2ba/plugin_helper.py)、[functions.py](https://github.com/AmanCode22/deeperseeker/blob/afe8d266d2ba/functions.py)。结论针对当时部署版本。
- 本地测试拒绝非法 JSON、字段错误、截断与拒绝响应；不代表真实接口返回过 length。字段合规不保证语义忠实，默认“中”仍依赖 prompt；未评估成功率、延迟与成本。

## 未完成项

- 功能验收记录查看确认、剩余核心 REVIEW、用户先写的一分钟项目叙述。
- 反代 stop 边界复习暂缓；恢复时只验收未掌握内容，不重复已通过问题。
