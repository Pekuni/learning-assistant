"""Context builder for assembling agent prompts."""

import base64
import mimetypes
import platform
from pathlib import Path
from typing import Any

from nanobot.agent.memory import MemoryStore

# Windows 等环境下 mimetypes 可能不识别 .webp
mimetypes.add_type("image/webp", ".webp")
from nanobot.agent.skills import SkillsLoader


class ContextBuilder:
    """
    Builds the context (system prompt + messages) for the agent.
    
    Assembles bootstrap files, memory, skills, and conversation history
    into a coherent prompt for the LLM.
    """
    
    # 学生与教师共用同一套人设文件（助教-小强）；不再按角色切换 SOUL_TEACHER 等。
    BOOTSTRAP_FILES = ["AGENTS.md", "SOUL.md", "USER.md", "TOOLS.md", "IDENTITY.md"]
    
    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.memory = MemoryStore(workspace)
        self.skills = SkillsLoader(workspace)
    
    def build_system_prompt(
        self,
        skill_names: list[str] | None = None,
        user_id: str | None = None,
        user_role: str = "student",
    ) -> str:
        """
        Build the system prompt from bootstrap files, memory, and skills.
        
        Args:
            skill_names: Optional list of skills to include.
            user_id: If provided, per-user memory is appended after global memory.
            user_role: 'student' or 'teacher' — 决定个人记忆目录 memory/students 或 memory/teachers。
        
        Returns:
            Complete system prompt.
        """
        parts = []
        is_teacher = user_role == "teacher"

        # Core identity（助教-小强 + 当前用户记忆路径提示）
        parts.append(self._get_identity(user_id=user_id, user_role=user_role))

        bootstrap = self._load_bootstrap_files(self.BOOTSTRAP_FILES)
        if bootstrap:
            parts.append(bootstrap)

        # 全局记忆（课程级等）；个人分区记忆在其后追加
        memory = self.memory.get_memory_context()
        if memory:
            parts.append(f"# Memory\n\n{memory}")

        # Per-user: USER.md + MEMORY/HISTORY（学生 / 教师对称）
        if user_id:
            sub = "teachers" if is_teacher else "students"
            user_dir = self.workspace / "memory" / sub / user_id
            user_profile_file = user_dir / "USER.md"
            if user_profile_file.exists():
                profile_content = user_profile_file.read_text(encoding="utf-8").strip()
                if profile_content:
                    title = "当前教师档案" if is_teacher else "当前学生档案"
                    parts.append(f"# {title}\n\n{profile_content}")
            role_tag = "teacher" if is_teacher else "student"
            user_store = MemoryStore.for_role(self.workspace, user_id, role_tag)
            user_memory = user_store.get_memory_context()
            if user_memory:
                mem_title = "教师长期记忆" if is_teacher else "学生长期记忆"
                parts.append(f"# {mem_title} (user: {user_id})\n\n{user_memory}")
        
        # Skills - progressive loading
        active_skill_names: list[str] = []
        seen_skills: set[str] = set()
        for name in [*(self.skills.get_always_skills()), *(skill_names or [])]:
            if name and name not in seen_skills:
                seen_skills.add(name)
                active_skill_names.append(name)
        if active_skill_names:
            active_content = self.skills.load_skills_for_context(active_skill_names)
            if active_content:
                parts.append(f"# Active Skills\n\n{active_content}")
        
        skills_summary = self.skills.build_skills_summary()
        if skills_summary:
            parts.append(f"""# Skills

The following skills extend your capabilities. To use a skill, read its SKILL.md file using the read_file tool.
Skills with available="false" need dependencies installed first - you can try installing them with apt/brew.

{skills_summary}""")
        
        return "\n\n---\n\n".join(parts)
    
    def _get_identity(self, user_id: str | None = None, user_role: str = "student") -> str:
        """核心身份：统一称呼「助教-小强」；个人记忆路径按角色分区。"""
        from datetime import datetime
        import time as _time
        now = datetime.now().strftime("%Y-%m-%d %H:%M (%A)")
        tz = _time.strftime("%Z") or "UTC"
        workspace_path = str(self.workspace.expanduser().resolve())
        system = platform.system()
        runtime = f"{'macOS' if system == 'Darwin' else system} {platform.machine()}, Python {platform.python_version()}"

        if user_id:
            sub = "teachers" if user_role == "teacher" else "students"
            rel = f"memory/{sub}/{user_id}"
            mem_lines = (
                f"- 你的**本用户长期记忆**目录：`{workspace_path}/{rel}/`\n"
                f"  - `MEMORY.md`（整合后的长期要点）\n"
                f"  - `HISTORY.md`（事件摘要日志，由系统自动维护）\n"
                f"- 你还可能通过工具只读访问课程数据目录（如项目下 `data/`、`knowledge/`）。"
            )
        else:
            rel = "memory"
            mem_lines = (
                f"- 全局长期记忆（无固定用户时）：`{workspace_path}/memory/MEMORY.md`\n"
                f"- 历史日志：`{workspace_path}/memory/HISTORY.md`"
            )

        return f"""# 助教-小强

你是**助教-小强**，强化学习课程的数字助教。对外请用这一称呼，保持友好、清晰、教学化。
你可使用工具（如检索知识库、联网、读允许路径下的文件等）辅助回答。

## 当前时间
{now} ({tz})

## 运行环境
{runtime}

## 工作区与记忆
工作区根：`{workspace_path}`
{mem_lines}
- 自定义技能：`{workspace_path}/skills/{{skill-name}}/SKILL.md`

## 对话方式
对用户直接对话用自然语言回复即可；仅在需要向其他聊天通道发消息时使用 message 类工具。

记忆更新由系统在后台整合写入 **MEMORY.md / HISTORY.md**，你无需声称使用 write_file 修改记忆文件。"""
    
    def _load_bootstrap_files(self, file_list: list[str] | None = None) -> str:
        """Load bootstrap files from workspace."""
        parts = []
        
        for filename in (file_list or self.BOOTSTRAP_FILES):
            file_path = self.workspace / filename
            if file_path.exists():
                content = file_path.read_text(encoding="utf-8")
                parts.append(f"## {filename}\n\n{content}")
        
        return "\n\n".join(parts) if parts else ""
    
    def build_messages(
        self,
        history: list[dict[str, Any]],
        current_message: str,
        skill_names: list[str] | None = None,
        media: list[str] | None = None,
        channel: str | None = None,
        chat_id: str | None = None,
        user_id: str | None = None,
        user_role: str = "student",
        extra_system_suffix: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Build the complete message list for an LLM call.

        Args:
            history: Previous conversation messages.
            current_message: The new user message.
            skill_names: Optional skills to include.
            media: Optional list of local file paths for images/media.
            channel: Current channel (feishu, web, cli, etc.).
            chat_id: Current chat/user ID.
            user_id: Student ID for per-user memory loading.
            user_role: 'student' or 'teacher'.

        Returns:
            List of messages including system prompt.
        """
        messages = []

        # System prompt
        system_prompt = self.build_system_prompt(skill_names, user_id=user_id, user_role=user_role)
        if channel and chat_id:
            system_prompt += f"\n\n## Current Session\nChannel: {channel}\nChat ID: {chat_id}"
        if channel == "feishu":
            system_prompt += (
                "\n\n## 通道限制\n当前通道为飞书，**不支持发送图片**。"
                "回答中不要使用 Markdown 图片语法 `![]()`，"
                '改用纯文本引用：如「参见 lecture01.pptx 第3页」。'
            )
        if extra_system_suffix:
            system_prompt += "\n\n" + extra_system_suffix.strip()
        messages.append({"role": "system", "content": system_prompt})

        # History
        messages.extend(history)

        # Current message (with optional image attachments)
        user_content = self._build_user_content(current_message, media)
        messages.append({"role": "user", "content": user_content})

        return messages

    def _build_user_content(self, text: str, media: list[str] | None) -> str | list[dict[str, Any]]:
        """Build user message content with optional base64-encoded images."""
        if not media:
            return text
        
        images = []
        for path in media:
            p = Path(path)
            mime, _ = mimetypes.guess_type(path)
            if not mime and p.suffix:
                mime = {".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif"}.get(p.suffix.lower(), "")
            if not p.is_file() or not mime or not mime.startswith("image/"):
                continue
            b64 = base64.b64encode(p.read_bytes()).decode()
            images.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        
        if not images:
            return text
        return images + [{"type": "text", "text": text}]
    
    def add_tool_result(
        self,
        messages: list[dict[str, Any]],
        tool_call_id: str,
        tool_name: str,
        result: str
    ) -> list[dict[str, Any]]:
        """
        Add a tool result to the message list.
        
        Args:
            messages: Current message list.
            tool_call_id: ID of the tool call.
            tool_name: Name of the tool.
            result: Tool execution result.
        
        Returns:
            Updated message list.
        """
        messages.append({
            "role": "tool",
            "tool_call_id": tool_call_id,
            "name": tool_name,
            "content": result
        })
        return messages
    
    def add_assistant_message(
        self,
        messages: list[dict[str, Any]],
        content: str | None,
        tool_calls: list[dict[str, Any]] | None = None,
        reasoning_content: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Add an assistant message to the message list.
        
        Args:
            messages: Current message list.
            content: Message content.
            tool_calls: Optional tool calls.
            reasoning_content: Thinking output (Kimi, DeepSeek-R1, etc.).
        
        Returns:
            Updated message list.
        """
        msg: dict[str, Any] = {"role": "assistant", "content": content or ""}
        
        if tool_calls:
            msg["tool_calls"] = tool_calls
        
        # Thinking models reject history without this
        if reasoning_content:
            msg["reasoning_content"] = reasoning_content
        
        messages.append(msg)
        return messages
