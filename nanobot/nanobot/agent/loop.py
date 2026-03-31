"""Agent loop: the core processing engine."""

import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, TYPE_CHECKING

from loguru import logger

from nanobot.bus.events import InboundMessage, OutboundMessage
from nanobot.bus.queue import MessageBus
from nanobot.providers.base import LLMProvider
from nanobot.agent.context import ContextBuilder
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.agent.tools.filesystem import ReadFileTool, WriteFileTool, EditFileTool, ListDirTool
from nanobot.agent.tools.shell import ExecTool
from nanobot.agent.tools.web import WebSearchTool, WebFetchTool
from nanobot.agent.tools.message import MessageTool
from nanobot.agent.tools.spawn import SpawnTool
from nanobot.agent.tools.cron import CronTool
from nanobot.agent.tools.describe_image import DescribeImageTool
from nanobot.agent.tools.knowledge import KnowledgeQueryTool
from nanobot.agent.tools.slide_query import SlideQueryTool
from nanobot.agent.tools.enriched_lecture_catalog import ListEnrichedLecturesTool
from nanobot.agent.tools.enriched_lecture_read import EnrichedLectureReadTool
from nanobot.agent.tools.lecture_enriched_context import attach_lecture_context, detach_lecture_context
from nanobot.agent.tools.teacher_inbox import (
    ListTeacherInboxTool,
    SubmitToTeacherInboxTool,
    UpdateTeacherInboxItemTool,
)
from nanobot.agent.tools.teacher_stats_async import (
    GetBackgroundStatsJobTool,
    StartBackgroundStatsJobTool,
)
from nanobot.agent.tool_request_context import tool_request_context_reset, tool_request_context_set
from nanobot.agent.memory import MemoryStore
from nanobot.agent.media_store import MediaStore
from nanobot.agent.subagent import SubagentManager
from nanobot.session.manager import Session, SessionManager

if TYPE_CHECKING:
    from nanobot.config.schema import ExecToolConfig
    from nanobot.cron.service import CronService


def _lecture_extra_system_suffix(metadata: dict[str, Any] | None) -> str | None:
    """Web 讲义模式：提示模型用 enriched_lecture_read 拉多页内容。"""
    md = metadata or {}
    eid = md.get("lecture_enriched_id")
    if not eid:
        return None
    eid_s = str(eid)
    return (
        "## Web 讲义学习（enriched）\n"
        "- 用户消息里可能只有**当前页摘要**；涉及**整章总结、多页对比、上一页与当前页关系**等，"
        "必须先调用工具 `enriched_lecture_read`（`scope` 用 `neighbor` / `range` / `all`），再作答。\n"
        f"- **当前讲义数据 ID**（与 `.enriched.json` 文件名前缀一致）：`{eid_s}`。"
        "调用 `enriched_lecture_read` 时请**省略 `enriched_id` 参数**，或仅传入与此完全相同的字符串；"
        "不要使用用户消息里的「课程简称 / lecture_stem」代替（二者常不一致）。\n"
        "- 需要拓展资料可继续用 `knowledge_query`、`web_search`。\n"
        "- 勿编造未经工具读取的页面内容。"
    )

def _lecture_extra_system_suffix(metadata: dict[str, Any] | None) -> str | None:
    """Lecture mode routing rules for enriched lecture reading."""
    md = metadata or {}
    eid = md.get("lecture_enriched_id")
    if not eid:
        return None
    eid_s = str(eid)
    return (
        "## Web 讲义学习模式（enriched）\n"
        f"- 当前讲义数据 ID：`{eid_s}`。调用 `enriched_lecture_read` 时优先省略 `enriched_id`，"
        "或仅传入与该 ID 完全一致的值；不要用 lecture_stem 或课程简称替代。\n"
        "- 这是讲义模式硬规则，决策顺序必须固定为：`current -> neighbor -> range/all -> knowledge_query(textbook) -> web_search/web_fetch`。\n"
        "- 如果用户问“这页/当前页/上面这个/这里/练习X.Y/例X.Y/定理X.Y/公式(X.Y)/图X.Y/算法X.Y”，"
        "必须先调用 `enriched_lecture_read`，从 `scope=current` 开始；当前页不够再看 `neighbor`，仍不够再看 `range` 或 `all`。\n"
        "- 如果当前页或邻页只是引用“教材某页练习XX”而没有题干或正文，先明确这是讲义中的教材编号引用，再调用 "
        "`knowledge_query` 检索教材，参数优先使用 `corpus=\"textbook\"`、`mode=\"hybrid\"`、`top_k=6`。\n"
        "- 只有在 enriched 讲义和教材知识库都不足以回答时，才允许使用 `web_search` 或 `web_fetch`。\n"
        "- 回答时请明确来源属于：当前讲义、邻页/整讲、教材知识库、或联网结果；不要编造未读取到的页面内容。"
    )


def _lecture_skill_names(metadata: dict[str, Any] | None) -> list[str]:
    """Force-enable lecture-enriched when the request is bound to a lecture."""
    if (metadata or {}).get("lecture_enriched_id"):
        return ["lecture-enriched"]
    return []


class AgentLoop:
    """
    The agent loop is the core processing engine.

    It:
    1. Receives messages from the bus
    2. Builds context with history, memory, skills
    3. Calls the LLM
    4. Executes tool calls
    5. Sends responses back
    """

    def __init__(
        self,
        bus: MessageBus,
        provider: LLMProvider,
        workspace: Path,
        model: str | None = None,
        max_iterations: int = 20,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        memory_window: int = 50,
        consolidation_threshold: int = 10,
        brave_api_key: str | None = None,
        exec_config: "ExecToolConfig | None" = None,
        cron_service: "CronService | None" = None,
        restrict_to_workspace: bool = False,
        session_manager: SessionManager | None = None,
    ):
        from nanobot.config.schema import ExecToolConfig
        self.bus = bus
        self.provider = provider
        self.workspace = workspace
        self.model = model or provider.get_default_model()
        self.max_iterations = max_iterations
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.memory_window = memory_window
        self.consolidation_threshold = consolidation_threshold
        self.brave_api_key = brave_api_key
        self.exec_config = exec_config or ExecToolConfig()
        self.cron_service = cron_service
        self.restrict_to_workspace = restrict_to_workspace

        self.context = ContextBuilder(workspace)

        def _web_session_subdir(key: str) -> Path | None:
            if not key.startswith("web_user:"):
                return None
            uid, r = AgentLoop._resolve_user(key)
            if not uid:
                return None
            from nanobot.utils.helpers import get_data_path, ensure_dir, safe_filename

            bucket = "teachers" if r == "teacher" else "students"
            return ensure_dir(get_data_path() / "sessions" / "web" / bucket / safe_filename(uid))

        self.sessions = session_manager or SessionManager(
            workspace, session_subdir_for_key=_web_session_subdir
        )
        self._read_file_tool: ReadFileTool | None = None
        self.tools = ToolRegistry()
        self.subagents = SubagentManager(
            provider=provider,
            workspace=workspace,
            bus=bus,
            model=self.model,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            brave_api_key=brave_api_key,
            exec_config=self.exec_config,
            restrict_to_workspace=restrict_to_workspace,
        )
        
        self._running = False
        self.media_store = MediaStore(workspace)
        self._register_default_tools()
    
    def _register_default_tools(self) -> None:
        """Register the default set of tools."""
        project_root = Path.cwd().resolve()
        self._read_allowed_base = [project_root / "data", project_root / "knowledge"]
        self._read_file_tool = ReadFileTool(allowed_dirs=list(self._read_allowed_base))
        self.tools.register(self._read_file_tool)
        
        # Web tools
        # web_search uses Tavily API key from environment (TAVILY_API_KEY)
        self.tools.register(WebSearchTool())
        self.tools.register(WebFetchTool())

        # Knowledge RAG tool (local domain knowledge)
        self.tools.register(KnowledgeQueryTool())
        self.tools.register(SlideQueryTool())
        self.tools.register(ListEnrichedLecturesTool())
        self.tools.register(EnrichedLectureReadTool())
        self.tools.register(SubmitToTeacherInboxTool())

        # Message tool
        message_tool = MessageTool(send_callback=self.bus.publish_outbound)
        self.tools.register(message_tool)
        
        # Spawn tool (for subagents)
        spawn_tool = SpawnTool(manager=self.subagents)
        self.tools.register(spawn_tool)
        
        # Cron tool (for scheduling)
        if self.cron_service:
            self.tools.register(CronTool(self.cron_service))

        # Vision tool intentionally disabled in locked-down mode.

    def _register_teacher_tools(self) -> None:
        """Register analytics + 教师收件箱工具（幂等）。"""
        from nanobot.agent.tools.student_analytics import (
            ClassOverviewTool,
            ListStudentsTool,
            StudentDetailTool,
        )

        if not self.tools.get("list_students"):
            self.tools.register(ListStudentsTool())
            self.tools.register(StudentDetailTool())
            self.tools.register(ClassOverviewTool())
        if not self.tools.get("list_teacher_inbox"):
            self.tools.register(ListTeacherInboxTool())
            self.tools.register(UpdateTeacherInboxItemTool())
        if not self.tools.get("start_background_stats_job"):
            self.tools.register(StartBackgroundStatsJobTool())
            self.tools.register(GetBackgroundStatsJobTool())

    def _set_tool_context(self, channel: str, chat_id: str) -> None:
        """Update context for all tools that need routing info."""
        if message_tool := self.tools.get("message"):
            if isinstance(message_tool, MessageTool):
                message_tool.set_context(channel, chat_id)

        if spawn_tool := self.tools.get("spawn"):
            if isinstance(spawn_tool, SpawnTool):
                spawn_tool.set_context(channel, chat_id)

        if cron_tool := self.tools.get("cron"):
            if isinstance(cron_tool, CronTool):
                cron_tool.set_context(channel, chat_id)

    def _apply_read_scope(self, user_id: str | None, user_role: str) -> None:
        """按角色收紧 read_file 可见目录（学生仅本人 memory/students；教师另加 teachers）。"""
        if not self._read_file_tool:
            return
        project_root = Path.cwd().resolve()
        dirs: list[Path] = [project_root / "data", project_root / "knowledge"]
        ws = self.workspace.expanduser().resolve()
        if user_id:
            sid = str(user_id)
            if user_role == "teacher":
                dirs.append(ws / "memory" / "teachers" / sid)
            else:
                dirs.append(ws / "memory" / "students" / sid)
        self._read_file_tool._allowed_dirs = dirs

    def _is_reinforcement_learning_question(self, text: str) -> bool:
        """
        Heuristic check: does the question look like RL (Reinforcement Learning)?

        This is intentionally simple and biased towards recall: we would rather
       多查几次知识库，也不要漏查。
        """
        t = (text or "").lower()
        if not t:
            return False

        rl_keywords = [
            "reinforcement learning",
            "强化学习",
            "bellman",
            "贝尔曼",
            "mdp",
            "markov decision process",
            "value function",
            "价值函数",
            "q-learning",
            "sarsa",
            "policy gradient",
            "策略梯度",
            "advantage actor critic",
            "a2c",
            "a3c",
            "td(0)",
            "temporal difference",
            "时序差分",
            "monte carlo",
            "蒙特卡洛",
            "offline rl",
            "batch rl",
        ]
        # Allow user-extendable keywords without code changes:
        # workspace/rl_keywords.txt, one keyword per line (UTF-8).
        try:
            kw_path = self.workspace / "rl_keywords.txt"
            if kw_path.exists():
                extra = [
                    line.strip().lower()
                    for line in kw_path.read_text(encoding="utf-8").splitlines()
                    if line.strip() and not line.strip().startswith("#")
                ]
                rl_keywords.extend(extra)
        except Exception:
            # If reading fails, fall back to built-in keywords only.
            pass

        # Weak symbolic cues (helps when user uses math notation without explicit terms)
        # e.g., V(s), Q(s,a), π(a|s), gamma, epsilon-greedy, etc.
        symbolic_cues = [
            "v(",
            "q(",
            "pi(",
            "π(",
            "gamma",
            "\\gamma",
            "ε",
            "epsilon-greedy",
            "reward",
            "return g_t",
        ]

        return any(k in t for k in rl_keywords) or any(c in t for c in symbolic_cues)

    async def _prefetch_knowledge_if_needed(
        self,
        current_message: str,
        messages: list[dict[str, Any]],
        metadata: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """
        For RL questions, proactively call knowledge_query once before the main agent loop.

        This guarantees that the model sees at least one knowledge_query result for
        reinforcement learning style questions, even if it tries to answer from memory.
        """
        tools_used: list[str] = []
        if (metadata or {}).get("lecture_enriched_id"):
            return messages, tools_used

        if not self._is_reinforcement_learning_question(current_message):
            return messages, tools_used

        # Only prefetch if the tool is actually registered
        if not self.tools.has("knowledge_query"):
            return messages, tools_used

        try:
            result = await self.tools.execute(
                "knowledge_query",
                {"query": current_message, "mode": "hybrid"},
            )
            # Inject as a system message so all LLM providers accept it
            # (tool-role messages require a preceding assistant tool_call which we don't have)
            prefetch_note = (
                "[knowledge_query 预检索结果]\n"
                "以下是根据用户问题从本地知识库中检索到的参考资料，请结合这些内容回答：\n\n"
                f"{result}"
            )
            messages.append({"role": "system", "content": prefetch_note})
            tools_used.append("knowledge_query")
        except Exception as e:
            logger.error(f"Prefetch knowledge_query failed: {e}")

        return messages, tools_used

    async def _run_agent_loop(
        self,
        initial_messages: list[dict],
        *,
        trace: list[dict[str, Any]] | None = None,
    ) -> tuple[str | None, list[str]]:
        """
        Run the agent iteration loop.

        Args:
            initial_messages: Starting messages for the LLM conversation.
            trace: If set, append human-readable steps (model round, tool results).

        Returns:
            Tuple of (final_content, list_of_tools_used).
        """
        messages = initial_messages
        iteration = 0
        final_content = None
        tools_used: list[str] = []

        while iteration < self.max_iterations:
            iteration += 1

            response = await self.provider.chat(
                messages=messages,
                tools=self.tools.get_definitions(),
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )

            if trace is not None:
                step: dict[str, Any] = {
                    "type": "model",
                    "iteration": iteration,
                }
                if response.content and response.content.strip():
                    step["content_preview"] = response.content[:600]
                if getattr(response, "reasoning_content", None):
                    rc = response.reasoning_content or ""
                    step["reasoning_preview"] = rc[:2000] + ("…" if len(rc) > 2000 else "")
                if response.has_tool_calls and response.tool_calls:
                    step["tool_calls"] = [
                        {"name": tc.name, "arguments": tc.arguments}
                        for tc in response.tool_calls
                    ]
                trace.append(step)

            if response.has_tool_calls:
                tool_call_dicts = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments)
                        }
                    }
                    for tc in response.tool_calls
                ]
                messages = self.context.add_assistant_message(
                    messages, response.content, tool_call_dicts,
                    reasoning_content=response.reasoning_content,
                )

                for tool_call in response.tool_calls:
                    tools_used.append(tool_call.name)
                    args_str = json.dumps(tool_call.arguments, ensure_ascii=False)
                    logger.info(f"Tool call: {tool_call.name}({args_str[:200]})")
                    result = await self.tools.execute(tool_call.name, tool_call.arguments)
                    messages = self.context.add_tool_result(
                        messages, tool_call.id, tool_call.name, result
                    )
                    if trace is not None:
                        body = result if isinstance(result, str) else str(result)
                        cap = 4000
                        trace.append({
                            "type": "tool_result",
                            "name": tool_call.name,
                            "length_chars": len(body),
                            "preview": body[:cap] + ("…" if len(body) > cap else ""),
                        })
                messages.append({"role": "user", "content": "Reflect on the results and decide next steps."})
            else:
                final_content = response.content
                break

        return final_content, tools_used

    async def run(self) -> None:
        """Run the agent loop, processing messages from the bus."""
        self._running = True
        logger.info("Agent loop started")

        while self._running:
            try:
                msg = await asyncio.wait_for(
                    self.bus.consume_inbound(),
                    timeout=1.0
                )
                try:
                    response = await self._process_message(msg)
                    if response:
                        await self.bus.publish_outbound(response)
                except Exception as e:
                    logger.error(f"Error processing message: {e}")
                    await self.bus.publish_outbound(OutboundMessage(
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        content=f"Sorry, I encountered an error: {str(e)}"
                    ))
            except asyncio.TimeoutError:
                continue
    
    def stop(self) -> None:
        """Stop the agent loop."""
        self._running = False
        logger.info("Agent loop stopping")
    
    async def _process_message(self, msg: InboundMessage, session_key: str | None = None) -> OutboundMessage | None:
        """
        Process a single inbound message.
        
        Args:
            msg: The inbound message to process.
            session_key: Override session key (used by process_direct).
        
        Returns:
            The response message, or None if no response needed.
        """
        # System messages route back via chat_id ("channel:chat_id")
        if msg.channel == "system":
            return await self._process_system_message(msg)
        
        preview = msg.content[:80] + "..." if len(msg.content) > 80 else msg.content
        t0 = time.perf_counter()
        logger.info(f"Processing message from {msg.channel}:{msg.sender_id}: {preview}")
        
        key = session_key or msg.session_key
        session = self.sessions.get_or_create(key)
        user_id, user_role = self._resolve_user(key)
        _ctx_tok = tool_request_context_set(user_id, user_role, key)
        try:
            return await self._process_message_inner(
                msg, session, key, user_id, user_role, t0=t0
            )
        finally:
            tool_request_context_reset(_ctx_tok)

    async def _process_message_inner(
        self,
        msg: InboundMessage,
        session: Session,
        key: str,
        user_id: str | None,
        user_role: str,
        *,
        t0: float,
    ) -> OutboundMessage | None:
        self._apply_read_scope(user_id, user_role)

        if user_id:
            self._ensure_participant_profile(user_id, user_role)

        if user_role == "teacher":
            self._register_teacher_tools()

        # Handle slash commands
        cmd = msg.content.strip().lower()
        if cmd == "/new":
            # Capture messages before clearing (avoid race condition with background task)
            messages_to_archive = session.messages.copy()
            session.clear()
            self.sessions.save(session)
            self.sessions.invalidate(session.key)

            async def _consolidate_and_cleanup():
                temp_session = Session(key=session.key)
                temp_session.messages = messages_to_archive
                await self._consolidate_memory(
                    temp_session, archive_all=True, user_id=user_id, user_role=user_role
                )

            asyncio.create_task(_consolidate_and_cleanup())
            return OutboundMessage(channel=msg.channel, chat_id=msg.chat_id,
                                  content="New session started. Memory consolidation in progress.")
        if cmd == "/help":
            return OutboundMessage(channel=msg.channel, chat_id=msg.chat_id,
                                  content="助教-小强 命令：\n/new — 开始新对话\n/help — 显示可用命令")
        
        new_since_last = len(session.messages) - session.last_consolidated
        if new_since_last >= self.consolidation_threshold:
            asyncio.create_task(
                self._consolidate_memory(session, user_id=user_id, user_role=user_role)
            )

        self._set_tool_context(msg.channel, msg.chat_id)

        lec_token = attach_lecture_context(msg.metadata)
        try:
            # Pack images: call vision once per image, store description + time, then use text only
            current_message = msg.content
            media_for_build = msg.media if msg.media else None
            if media_for_build:
                packed_parts = []
                for path in media_for_build:
                    record = self.media_store.get(path)
                    if not record:
                        desc = await self.tools.execute("describe_image", {"image_path": path})
                        preview = (desc[:80] + "…") if len(desc) > 80 else desc
                        logger.debug(f"describe_image result for {path}: {preview}")
                        ts = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
                        self.media_store.set(
                            path,
                            description=desc,
                            message_id=(msg.metadata or {}).get("message_id"),
                            channel=msg.channel,
                            sender_id=msg.sender_id,
                            timestamp_iso=ts,
                        )
                        record = self.media_store.get(path)
                    if record:
                        t = record.get("timestamp_iso", "")
                        try:
                            dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
                            t = dt.strftime("%Y-%m-%d %H:%M")
                        except Exception:
                            pass
                        packed_parts.append(
                            f"[图片 发送时间：{t} | 描述：{record.get('description', '')}]"
                        )
                if packed_parts:
                    extra = msg.content.strip() if msg.content.strip() and msg.content.strip() != "[image]" else ""
                    current_message = "\n".join(packed_parts) + ("\n" + extra if extra else "")
                    media_for_build = None  # model sees text only, no raw image
                    logger.info(f"[timing] image pack (describe_image+store): {time.perf_counter() - t0:.1f}s")

            initial_messages = self.context.build_messages(
                history=session.get_history(max_messages=self.memory_window),
                current_message=current_message,
                skill_names=_lecture_skill_names(msg.metadata),
                media=media_for_build,
                channel=msg.channel,
                chat_id=msg.chat_id,
                user_id=user_id,
                user_role=user_role,
                extra_system_suffix=_lecture_extra_system_suffix(msg.metadata),
            )
            # Code-level routing: for RL questions, prefetch knowledge_query once
            prefetch_tools: list[str] = []
            initial_messages, prefetch_tools = await self._prefetch_knowledge_if_needed(
                current_message=current_message,
                messages=initial_messages,
                metadata=msg.metadata,
            )
            want_trace = bool((msg.metadata or {}).get("include_agent_trace"))
            trace_list: list[dict[str, Any]] | None = [] if want_trace else None

            t_before_loop = time.perf_counter()
            final_content, tools_used = await self._run_agent_loop(
                initial_messages, trace=trace_list
            )
            logger.info(f"[timing] agent_loop (LLM+tools): {time.perf_counter() - t_before_loop:.1f}s")

            if final_content is None:
                final_content = "I've completed processing but have no response to give."

            # Merge prefetch tools (if any) with tools used inside the loop
            all_tools_used = (prefetch_tools or []) + (tools_used or [])

            preview = final_content[:120] + "..." if len(final_content) > 120 else final_content
            logger.info(
                f"[timing] total: {time.perf_counter() - t0:.1f}s | "
                f"Response to {msg.channel}:{msg.sender_id}: {preview}"
            )

            stored_user = (msg.metadata or {}).get("history_user_content")
            if stored_user is None or not isinstance(stored_user, str):
                stored_user = current_message
            session.add_message("user", stored_user)
            session.add_message(
                "assistant",
                final_content,
                tools_used=all_tools_used if all_tools_used else None,
            )
            self.sessions.save(session)

            out_meta = dict(msg.metadata or {})
            out_meta.pop("include_agent_trace", None)
            if trace_list is not None:
                out_meta["agent_trace"] = trace_list

            return OutboundMessage(
                channel=msg.channel,
                chat_id=msg.chat_id,
                content=final_content,
                metadata=out_meta,
            )
        finally:
            detach_lecture_context(lec_token)
    
    async def _process_system_message(self, msg: InboundMessage) -> OutboundMessage | None:
        """
        Process a system message (e.g., subagent announce).
        
        The chat_id field contains "original_channel:original_chat_id" to route
        the response back to the correct destination.
        """
        logger.info(f"Processing system message from {msg.sender_id}")
        
        # Parse origin from chat_id (format: "channel:chat_id")
        if ":" in msg.chat_id:
            parts = msg.chat_id.split(":", 1)
            origin_channel = parts[0]
            origin_chat_id = parts[1]
        else:
            # Fallback
            origin_channel = "cli"
            origin_chat_id = msg.chat_id
        
        session_key = f"{origin_channel}:{origin_chat_id}"
        session = self.sessions.get_or_create(session_key)
        self._set_tool_context(origin_channel, origin_chat_id)
        initial_messages = self.context.build_messages(
            history=session.get_history(max_messages=self.memory_window),
            current_message=msg.content,
            channel=origin_channel,
            chat_id=origin_chat_id,
        )
        final_content, _ = await self._run_agent_loop(initial_messages)

        if final_content is None:
            final_content = "Background task completed."
        
        session.add_message("user", f"[System: {msg.sender_id}] {msg.content}")
        session.add_message("assistant", final_content)
        self.sessions.save(session)
        
        return OutboundMessage(
            channel=origin_channel,
            chat_id=origin_chat_id,
            content=final_content
        )
    
    # Feishu open_id → {user_id, role} mapping (loaded lazily, cached)
    _feishu_map: dict[str, dict[str, str]] | None = None
    _feishu_map_mtime: float = 0.0
    # user_id → role lookup (populated alongside _feishu_map)
    _user_roles: dict[str, str] | None = None

    @classmethod
    def _load_feishu_mapping(cls) -> dict[str, dict[str, str]]:
        """Load feishu_open_id → {user_id, role} and user_id → role from users.jsonl.

        Cached in memory; refreshes when the file's mtime changes.
        """
        from nanobot.utils.helpers import get_data_path
        users_file = get_data_path() / "students" / "users.jsonl"
        if not users_file.exists():
            cls._feishu_map = {}
            cls._user_roles = {}
            return cls._feishu_map

        mtime = users_file.stat().st_mtime
        if cls._feishu_map is not None and mtime == cls._feishu_map_mtime:
            return cls._feishu_map

        mapping: dict[str, dict[str, str]] = {}
        roles: dict[str, str] = {}
        for line in users_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                user_id = str(record.get("id", ""))
                role = record.get("role", "student")
                open_id = record.get("feishu_open_id", "")
                if user_id:
                    roles[user_id] = role
                if open_id and user_id:
                    mapping[open_id] = {"user_id": user_id, "role": role}
            except Exception:
                pass
        cls._feishu_map = mapping
        cls._feishu_map_mtime = mtime
        cls._user_roles = roles
        return cls._feishu_map

    @classmethod
    def _resolve_user(cls, key: str) -> tuple[str | None, str]:
        """Resolve session key to (user_id, role).

        Returns:
            (user_id, role) where role is 'student', 'teacher', or 'unknown'.
        """
        if not key:
            return None, "unknown"

        if key.startswith("web_user:"):
            rest = key[len("web_user:"):].strip()
            if not rest:
                return None, "unknown"
            # Web 讲义会话：web_user:<学号>:enriched:<讲义id>，学号后仍有冒号；
            # 不能把整段当作 user_id，否则 Windows 下无法创建目录（WinError 123）。
            if ":enriched:" in rest:
                uid = rest.split(":enriched:", 1)[0].strip()
            else:
                uid = rest
            if uid:
                cls._load_feishu_mapping()  # ensures _user_roles is populated
                role = (cls._user_roles or {}).get(uid, "student")
                return uid, role
            return None, "unknown"

        if key.startswith("feishu:"):
            open_id = key[len("feishu:"):]
            if open_id:
                mapping = cls._load_feishu_mapping()
                entry = mapping.get(open_id)
                if entry:
                    return entry["user_id"], entry["role"]
            return None, "unknown"

        return None, "unknown"

    @classmethod
    def _get_user_id_from_session_key(cls, key: str) -> str | None:
        """Extract user_id from session key (backward compatible wrapper)."""
        user_id, _ = cls._resolve_user(key)
        return user_id

    def _ensure_participant_profile(self, user_id: str, user_role: str) -> None:
        """Create USER.md for student or teacher on first encounter."""
        is_teacher = user_role == "teacher"
        sub = "teachers" if is_teacher else "students"
        user_dir = self.workspace / "memory" / sub / user_id
        profile_file = user_dir / "USER.md"
        if profile_file.exists():
            return
        user_dir.mkdir(parents=True, exist_ok=True)

        from nanobot.utils.helpers import get_data_path
        users_file = get_data_path() / "students" / "users.jsonl"
        name, class_ = user_id, "未知班级"
        if users_file.exists():
            for line in users_file.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line.strip())
                    if str(rec.get("id", "")) == user_id:
                        name = rec.get("name", user_id)
                        class_ = rec.get("class", "未知班级")
                        break
                except Exception:
                    pass

        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        from nanobot.utils.participant_profiles import student_user_md, teacher_user_md

        if is_teacher:
            content = teacher_user_md(user_id, name, now)
            logger.info(f"Created teacher profile for {user_id}")
        else:
            content = student_user_md(user_id, name, class_, now)
            logger.info(f"Created student profile for {user_id}")
        profile_file.write_text(content, encoding="utf-8")

    async def _consolidate_memory(
        self,
        session,
        archive_all: bool = False,
        user_id: str | None = None,
        user_role: str = "student",
    ) -> None:
        """Consolidate old messages into MEMORY.md + HISTORY.md.

        Args:
            archive_all: If True, clear all messages and reset session (for /new command).
                       If False, only write to files without modifying session.
            user_id: If provided, write to per-user memory (students/ or teachers/).
            user_role: Used with user_id to pick memory partition; non-teacher → students.
        """
        if user_id:
            role_for_mem = "teacher" if user_role == "teacher" else "student"
            memory = MemoryStore.for_role(self.workspace, user_id, role_for_mem)
        else:
            memory = MemoryStore(self.workspace)

        if archive_all:
            old_messages = session.messages
            keep_count = 0
            logger.info(f"Memory consolidation (archive_all): {len(session.messages)} total messages archived")
        else:
            keep_count = self.consolidation_threshold
            end_idx = len(session.messages) - keep_count
            if end_idx <= session.last_consolidated:
                logger.debug(f"Session {session.key}: No new messages to consolidate (end_idx={end_idx}, last_consolidated={session.last_consolidated})")
                return

            old_messages = session.messages[session.last_consolidated:end_idx]
            if not old_messages:
                return
            logger.info(f"Memory consolidation started: total={len(session.messages)}, consolidating [{session.last_consolidated}:{end_idx}] ({len(old_messages)} msgs), keep_tail={keep_count}")

        lines = []
        for m in old_messages:
            if not m.get("content"):
                continue
            tools = f" [tools: {', '.join(m['tools_used'])}]" if m.get("tools_used") else ""
            lines.append(f"[{m.get('timestamp', '?')[:16]}] {m['role'].upper()}{tools}: {m['content']}")
        conversation = "\n".join(lines)
        current_memory = memory.read_long_term()

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        if user_role == "teacher":
            prompt = f"""你是强化学习课程「助教-小强」侧的记忆整合代理。请处理以下**教师与助教**的对话片段，以JSON格式返回。

返回的JSON需包含且仅包含两个字段：

1. "history_entry"：用2-4句话总结本次对话，开头加时间戳 [{now_str}]。可记录：教学安排、班级情况、资料与作业、答疑策略、与课程管理相关的决定等。

2. "memory_update"：更新后的长期记忆（纯文本）。在现有记忆上补充或更新：教学风格偏好、常提需求、班级共性、待办备忘等。若无新信息则原样返回当前长期记忆。

## 当前长期记忆
{current_memory or "（暂无）"}

## 待整合对话
{conversation}

只返回合法的JSON，不要有任何markdown代码块。"""
        else:
            prompt = f"""你是强化学习课程助教的记忆整合代理。请处理以下学生与助教的对话片段，提取教学关键信息，以JSON格式返回。

返回的JSON需包含且仅包含两个字段：

1. "history_entry"：用2-4句话总结本次对话的核心内容，开头加时间戳 [{now_str}]。重点记录：
   - 讨论的强化学习概念（如贝尔曼方程、TD学习、策略梯度等）
   - 学生提出的问题和助教的解释要点
   - 具体习题或例子（例：例3.9 回收机器人）
   - 学生表现出的困惑或误解

2. "memory_update"：更新后的长期记忆内容（纯文本，不是JSON）。在现有记忆基础上，补充或更新以下信息：
   - 已讨论过的RL概念及学生的掌握情况
   - 学生的学习特点和偏好（如喜欢类比 vs 公式推导）
   - 反复出现的疑问或误解点
   - 学生提到的个人信息（昵称、学习阶段等）
   若本次对话没有值得记录的新信息，原封不动返回现有记忆内容。

## 当前长期记忆
{current_memory or "（暂无）"}

## 待整合对话
{conversation}

只返回合法的JSON，不要有任何markdown代码块。"""

        try:
            response = await self.provider.chat(
                messages=[
                    {"role": "system", "content": "你是记忆整合助手，只输出合法的JSON，不添加任何其他内容。"},
                    {"role": "user", "content": prompt},
                ],
                model=self.model,
            )
            text = (response.content or "").strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            result = json.loads(text)

            if entry := result.get("history_entry"):
                memory.append_history(entry)
            if update := result.get("memory_update"):
                if update != current_memory:
                    memory.write_long_term(update)

            if archive_all:
                session.last_consolidated = 0
            else:
                session.last_consolidated = len(session.messages) - keep_count
            logger.info(f"Memory consolidation done: {len(session.messages)} messages, last_consolidated={session.last_consolidated}")
        except Exception as e:
            logger.error(f"Memory consolidation failed: {e}")

    async def process_direct(
        self,
        content: str,
        session_key: str = "cli:direct",
        channel: str = "cli",
        chat_id: str = "direct",
        history_user_content: str | None = None,
        lecture_enriched_id: str | None = None,
        lecture_page_idx: int | None = None,
        *,
        include_agent_trace: bool = False,
    ) -> str | tuple[str, list[dict[str, Any]]]:
        """
        Process a message directly (for CLI or cron usage).
        
        Args:
            content: The message content.
            session_key: Session identifier (overrides channel:chat_id for session lookup).
            channel: Source channel (for tool context routing).
            chat_id: Source chat ID (for tool context routing).
            history_user_content: If set, this string is stored in the session as the user
                turn instead of ``content`` (for display/history). The model still receives ``content``.
            lecture_enriched_id: Web 讲义绑定的 enriched 文件名前缀（启用 enriched_lecture_read 上下文）。
            lecture_page_idx: 当前 UI 页码（0-based）。
            include_agent_trace: If True, return ``(text, trace_list)`` for UI/debug.
        
        Returns:
            Assistant text, or ``(text, agent_trace)`` when ``include_agent_trace`` is True.
        """
        meta: dict[str, Any] = {}
        if history_user_content is not None:
            meta["history_user_content"] = history_user_content
        if lecture_enriched_id is not None:
            meta["lecture_enriched_id"] = lecture_enriched_id
        if lecture_page_idx is not None:
            meta["lecture_page_idx"] = int(lecture_page_idx)
        if include_agent_trace:
            meta["include_agent_trace"] = True
        msg = InboundMessage(
            channel=channel,
            sender_id="user",
            chat_id=chat_id,
            content=content,
            metadata=meta,
        )
        
        response = await self._process_message(msg, session_key=session_key)
        text = response.content if response else ""
        if include_agent_trace:
            trace = list((response.metadata or {}).get("agent_trace") or [])
            return (text, trace)
        return text
