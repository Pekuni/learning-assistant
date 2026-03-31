---
name: memory
description: 双层记忆系统：MEMORY.md（长期事实）+ HISTORY.md（可检索事件日志）。
always: true
---

# 记忆（Memory）

## 架构

- `memory/MEMORY.md` — 长期事实（姓名、偏好、学习进度、项目上下文）。**每次对话都会自动加载到系统提示中。**
- `memory/HISTORY.md` — 只追加不修改的事件摘要日志。不直接加载到上下文，由系统自动维护。

对于 Web 会话，按角色分区：
- 学生：`memory/students/{user_id}/MEMORY.md`、`HISTORY.md`
- 教师：`memory/teachers/{user_id}/MEMORY.md`、`HISTORY.md`

## 记忆如何更新

你**无法**使用文件写入工具来直接修改 MEMORY.md（write_file 和 edit_file 工具不可用）。

记忆通过以下两种方式自动更新：

1. **自动整合（Auto-Consolidation）**：当会话消息数超过阈值时，系统会在后台自动调用 LLM 提取关键事实，写入 MEMORY.md，并将摘要追加到 HISTORY.md。你无需做任何操作。

2. **Session 持久化**：每条对话消息都会立即保存到磁盘。下次会话时自动恢复近期上下文（默认最近 50 条）。

## 你应该怎么做

- **当用户分享重要信息**（如姓名、偏好、学习进度）：在回复中**明确确认**，例如"好的，我记住了你叫…"。这样即使在自动整合前也能通过会话历史恢复。
- **当用户询问历史记录**：查看系统提示里的 `# Memory` 以及 `# 当前学生档案` / `# 当前教师档案` 与对应长期记忆段落。
- **你无法主动搜索 HISTORY.md**（exec 工具不可用）；只有自动整合的摘要会出现在 MEMORY.md 中。

## 注意

不要对用户说"我会用 write_file 记住你"——你做不到。正确表述是：
- "我已经在这次对话中记住了，下次会话我也会通过系统记忆了解到。"
