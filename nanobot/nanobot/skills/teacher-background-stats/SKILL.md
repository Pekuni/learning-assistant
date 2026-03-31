---
name: teacher-background-stats
description: 教师用自然语言触发「后台学情统计」：不阻塞对话，完成后查结果或看工作台。
---

# 教师后台统计（自然语言）

## 何时用后台任务

当教师说类似：

- 「后台跑一下全班统计」
- 「生成学情报表，不要卡住对话」
- 「数据多，你慢慢算，好了告诉我」

应调用 **`start_background_stats_job`**（参数 `kind` 可省略，默认 `class_overview`）。

立即返回 **job_id**。向教师说明：

1. 任务在服务器后台线程执行（合并 **全班 MEMORY 摘要** + **课程提问埋点**）。
2. 完成后会在 `memory/teachers/{工号}/STATS_NOTIFICATIONS.md` **追加一行提示**。
3. 可用 **`get_background_stats_job`**，传入 `job_id` 拉取 `result_markdown`（可设 `max_chars` 控制长度）。
4. 也可打开 **Web 教师工作台 → 后台学情统计任务** 查看列表与全文。

## 何时仍用同步工具

- 快速扫一眼：`list_students`、`class_overview`（当场返回 JSON，量小即时）。
- 后台任务适合：**会话/学生多、希望对话不被长耗时拖住**。

## 状态说明

- `queued` / `running`：`get_background_stats_job` 会提示稍后重试。
- `done`：正文在 `result_markdown`。
- `error`：查看 `error` 字段。
