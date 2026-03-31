"""Shared USER.md templates for students and teachers (Web login + AgentLoop)."""


def student_user_md(user_id: str, name: str, class_: str, recorded_at: str) -> str:
    return f"""# 学生档案

- **学号**：{user_id}
- **姓名**：{name}
- **班级**：{class_}
- **首次登录**：{recorded_at}

## 学习背景

（尚未填写，将由对话中自动积累）

## 已掌握概念

（将由系统自动整合更新）

## 学习偏好

（将由对话中自动总结）
"""


def teacher_user_md(user_id: str, name: str, recorded_at: str) -> str:
    return f"""# 教师档案

- **工号/账号**：{user_id}
- **姓名**：{name}
- **首次记录**：{recorded_at}

## 教学风格与偏好

（由对话与系统自动整合更新）

## 课程管理备忘

（班级、作业、常见答疑要点等）
"""
