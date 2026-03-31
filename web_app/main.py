"""
Standalone web app for the learning assistant (nanobot).
Student-ID + password login; each student gets their own memory branch.

Concurrency: supports 50+ simultaneous students via asyncio.Semaphore,
per-user rate limiting, and request timeouts.
"""

import asyncio
import csv
import json
import logging
import os
import secrets
import threading
import time
import uuid
from datetime import datetime
from io import StringIO
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, unquote

from fastapi import FastAPI, Request, Form, HTTPException, File, UploadFile
from fastapi.responses import (
    HTMLResponse,
    RedirectResponse,
    JSONResponse,
    StreamingResponse,
    FileResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

logger = logging.getLogger("web_app")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

WEB_APP_SECRET = os.getenv("WEB_APP_SECRET", "")
if not WEB_APP_SECRET:
    WEB_APP_SECRET = secrets.token_urlsafe(32)
    logger.warning(
        "WEB_APP_SECRET 未设置，使用随机值（重启后 session 失效）。"
        "生产环境请设置环境变量 WEB_APP_SECRET。"
    )

MAX_CONCURRENT_LLM = int(os.getenv("MAX_CONCURRENT_LLM", "20"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "120"))
# 讲义多轮工具 + 大段 enriched 读取易超过普通聊天超时，单独放宽（秒）
LECTURE_CHAT_TIMEOUT = int(os.getenv("LECTURE_CHAT_TIMEOUT", "600"))
ANALYTICS_PREVIEW_MAX = int(os.getenv("ANALYTICS_PREVIEW_MAX", "240"))
TEACHER_UPLOAD_MAX_MB = int(os.getenv("TEACHER_UPLOAD_MAX_MB", "200"))

USERS_FILE = Path.cwd() / ".nanobot" / "students" / "users.jsonl"
_BASE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = Path(__file__).resolve().parent.parent

import sys

if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from web_app.course_constants import (
    COURSE_ID,
    MATERIAL_KIND_LABELS,
    SUPPORTED_MATERIAL_KINDS,
)
from web_app import course_db
from web_app import teacher_jobs
from web_app.enriched_catalog import (
    build_lecture_prompt_message,
    build_lecture_stub_context,
    list_catalog,
    load_enriched,
    pdf_path_for_lecture,
    resolve_safe_mineru_image,
)

# ---------------------------------------------------------------------------
# Password hashing (bcrypt preferred, plaintext fallback)
# ---------------------------------------------------------------------------

try:
    import bcrypt
    _BCRYPT_OK = True
except ImportError:
    _BCRYPT_OK = False
    logger.warning("bcrypt 未安装，密码将以明文比对。建议: pip install bcrypt")


def hash_password(plain: str) -> str:
    if _BCRYPT_OK:
        return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    return plain


def verify_password(plain: str, stored: str) -> bool:
    if _BCRYPT_OK and stored.startswith("$2"):
        return bcrypt.checkpw(plain.encode("utf-8"), stored.encode("utf-8"))
    return plain == stored


def _migrate_plaintext_passwords(users: dict) -> None:
    """Auto-hash plaintext passwords on first load when bcrypt is available."""
    if not _BCRYPT_OK:
        return
    changed = False
    for user in users.values():
        pw = user.get("password", "")
        if pw and not pw.startswith("$2"):
            user["password"] = hash_password(pw)
            changed = True
    if changed and USERS_FILE.exists():
        lines = [json.dumps(u, ensure_ascii=False) for u in users.values()]
        USERS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        logger.info("已将明文密码自动迁移为 bcrypt 哈希")


# ---------------------------------------------------------------------------
# User loading with file-mtime cache
# ---------------------------------------------------------------------------

_users_cache: Optional[dict] = None
_users_mtime: float = 0.0


def load_users() -> dict[str, dict]:
    global _users_cache, _users_mtime
    if not USERS_FILE.exists():
        return {}
    mtime = USERS_FILE.stat().st_mtime
    if _users_cache is not None and mtime == _users_mtime:
        return _users_cache

    users: dict[str, dict] = {}
    for line in USERS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
            users[str(record["id"])] = record
        except Exception:
            pass

    _migrate_plaintext_passwords(users)
    _users_cache = users
    _users_mtime = mtime
    return users


def authenticate(student_id: str, password: str) -> dict | None:
    users = load_users()
    user = users.get(student_id.strip())
    if user and verify_password(password.strip(), user.get("password", "")):
        return user
    return None


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------

_login_attempts: dict[str, list] = defaultdict(list)
_chat_timestamps: dict[str, list] = defaultdict(list)
LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "20"))
LOGIN_WINDOW = int(os.getenv("LOGIN_WINDOW", "300"))
CHAT_RATE_LIMIT = int(os.getenv("CHAT_RATE_LIMIT", "10"))
CHAT_WINDOW = 60  # 1 minute


def _check_rate_limit(store: dict, key: str, max_count: int, window: float) -> bool:
    now = time.time()
    timestamps = store[key]
    timestamps[:] = [t for t in timestamps if now - t < window]
    if len(timestamps) >= max_count:
        return False
    timestamps.append(now)
    return True


# ---------------------------------------------------------------------------
# Student profile
# ---------------------------------------------------------------------------

def ensure_student_profile(user: dict) -> None:
    """Create per-student USER.md on first login if it doesn't exist yet."""
    from datetime import datetime

    from nanobot.utils.helpers import get_data_path, ensure_dir
    from nanobot.utils.participant_profiles import student_user_md

    workspace = get_data_path() / "workspace"
    user_dir = ensure_dir(workspace / "memory" / "students" / str(user["id"]))
    profile_file = user_dir / "USER.md"
    if profile_file.exists():
        return

    name = user.get("name", str(user["id"]))
    class_ = user.get("class", "未知班级")
    first_login = datetime.now().strftime("%Y-%m-%d %H:%M")
    profile_file.write_text(
        student_user_md(str(user["id"]), name, class_, first_login),
        encoding="utf-8",
    )


def ensure_teacher_profile(user: dict) -> None:
    """教师首次登录时在 memory/teachers/{id} 创建 USER.md（与 AgentLoop 模板一致）。"""
    from datetime import datetime

    from nanobot.utils.helpers import get_data_path, ensure_dir
    from nanobot.utils.participant_profiles import teacher_user_md

    workspace = get_data_path() / "workspace"
    user_dir = ensure_dir(workspace / "memory" / "teachers" / str(user["id"]))
    profile_file = user_dir / "USER.md"
    if profile_file.exists():
        return

    name = user.get("name", str(user["id"]))
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    profile_file.write_text(
        teacher_user_md(str(user["id"]), name, now),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Nanobot bridge
# ---------------------------------------------------------------------------

agent_loop = None
_llm_semaphore: Optional[asyncio.Semaphore] = None
_course_conn = None
_ingest_lock: Optional[asyncio.Lock] = None


def get_course_conn():
    global _course_conn
    if _course_conn is None:
        raise RuntimeError("course database not initialized")
    return _course_conn


def _session_role(request: Request) -> str:
    r = request.session.get("role")
    return str(r) if r else "student"


def _is_teacher_session(request: Request) -> bool:
    return _is_authenticated(request) and _session_role(request) == "teacher"


def _require_teacher(request: Request) -> None:
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    if _session_role(request) != "teacher":
        raise HTTPException(status_code=403, detail="需要教师账号")


def _teacher_upload_root() -> Path:
    root = _REPO_ROOT / "data" / "uploads" / COURSE_ID
    root.mkdir(parents=True, exist_ok=True)
    return root


def _schedule_analytics(
    user_id: str,
    event: str,
    session_key: Optional[str],
    message: str,
) -> None:
    """非阻塞埋点（独立 SQLite 连接，避免跨线程共用连接）。"""
    max_prev = ANALYTICS_PREVIEW_MAX
    preview = (message[:max_prev] + "…") if len(message) > max_prev else message
    msg_len = len(message)

    def _run():
        try:
            conn = course_db.connect(_REPO_ROOT)
            course_db.init_schema(conn)
            try:
                course_db.analytics_insert(
                    conn,
                    course_id=COURSE_ID,
                    user_id=user_id,
                    event=event,
                    session_key=session_key,
                    message_len=msg_len,
                    text_preview=preview if max_prev > 0 else None,
                )
            finally:
                conn.close()
        except Exception as e:
            logger.warning("analytics insert failed: %s", e)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(asyncio.to_thread(_run))
    except RuntimeError:
        _run()


def _schedule_student_message_signals(
    user_id: str,
    user_role: str,
    session_key: str,
    message: str,
    source: str,
) -> None:
    """关键词兜底：教务向入库 / 体验向仅写 internal_ux_signals.jsonl（非阻塞）。"""

    def _run():
        try:
            from web_app.student_message_signals import apply_student_message_signals

            apply_student_message_signals(
                _REPO_ROOT,
                COURSE_ID,
                user_id,
                user_role,
                session_key,
                message,
                source,
            )
        except Exception as e:
            logger.warning("student_message_signals failed: %s", e)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(asyncio.to_thread(_run))
    except RuntimeError:
        _run()


def _make_provider(config):
    from nanobot.providers.litellm_provider import LiteLLMProvider
    p = config.get_provider()
    model = config.agents.defaults.model
    if not (p and p.api_key) and not model.startswith("ollama/"):
        raise ValueError("No API key configured. Set one in .nanobot/config.json")
    return LiteLLMProvider(
        api_key=p.api_key if p else None,
        api_base=config.get_api_base(),
        default_model=model,
        extra_headers=p.extra_headers if p else None,
        provider_name=config.get_provider_name(),
    )


async def _warmup_knowledge_cache() -> None:
    """Pre-build Chroma, BM25 and chunk-map caches in a background thread."""
    try:
        from knowledge.retrieve.pipeline import search_knowledge
        await asyncio.to_thread(search_knowledge, query="强化学习", k=1, hybrid=True)
        logger.info("Knowledge cache warmed up.")
    except Exception as e:
        logger.warning("Knowledge cache warm-up failed (non-fatal): %s", e)


async def init_agent():
    global agent_loop, _llm_semaphore
    _llm_semaphore = asyncio.Semaphore(MAX_CONCURRENT_LLM)
    try:
        from nanobot.config.loader import load_config
        from nanobot.bus.queue import MessageBus
        from nanobot.agent.loop import AgentLoop

        config = load_config()
        provider = _make_provider(config)
        bus = MessageBus()
        agent_loop = AgentLoop(
            bus=bus,
            provider=provider,
            workspace=config.workspace_path,
            model=config.agents.defaults.model,
            temperature=config.agents.defaults.temperature,
            max_tokens=config.agents.defaults.max_tokens,
            max_iterations=config.agents.defaults.max_tool_iterations,
            memory_window=config.agents.defaults.memory_window,
            consolidation_threshold=3,
            brave_api_key=config.tools.web.search.api_key or None,
            exec_config=config.tools.exec,
            cron_service=None,
            restrict_to_workspace=config.tools.restrict_to_workspace,
        )
    except Exception as e:
        agent_loop = None
        logger.warning("Nanobot agent init failed: %s", e)


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

async def _run_single_material_job(job_id: str) -> None:
    assert _ingest_lock is not None
    async with _ingest_lock:
        await asyncio.to_thread(
            teacher_jobs.run_material_job_sync,
            _REPO_ROOT,
            job_id,
            COURSE_ID,
        )


async def _resume_queued_material_jobs() -> None:
    await asyncio.sleep(1.5)
    try:
        conn = get_course_conn()
        pending = course_db.jobs_list_queued(conn, COURSE_ID)
    except Exception as e:
        logger.warning("resume jobs: list failed %s", e)
        return
    for row in pending:
        try:
            await _run_single_material_job(row["id"])
        except Exception as e:
            logger.warning("resume job %s failed: %s", row.get("id"), e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _course_conn, _ingest_lock
    _ingest_lock = asyncio.Lock()
    _course_conn = course_db.connect(_REPO_ROOT)
    course_db.init_schema(_course_conn)
    await init_agent()
    await _warmup_knowledge_cache()
    asyncio.create_task(_resume_queued_material_jobs())
    yield


app = FastAPI(title="Learning Assistant Web", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=WEB_APP_SECRET, max_age=86400 * 7)
app.mount("/static", StaticFiles(directory=str(_BASE_DIR / "static")), name="static")

_ASSETS_DIR = _BASE_DIR.parent / "data" / "assets"
_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")

templates = Jinja2Templates(directory=str(_BASE_DIR / "templates"))


def _is_authenticated(request: Request) -> bool:
    return request.session.get("authenticated") is True


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    if not _is_authenticated(request):
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": request.query_params.get("error"),
        })
    return templates.TemplateResponse("chat.html", {
        "request": request,
        "name": request.session.get("user_name", "同学"),
        "uid": request.session.get("user_id", ""),
        "is_teacher": _is_teacher_session(request),
    })


@app.post("/login")
async def login(request: Request, student_id: str = Form(...), password: str = Form(...)):
    client_ip = request.client.host if request.client else "unknown"
    if not _check_rate_limit(_login_attempts, client_ip, LOGIN_MAX_ATTEMPTS, LOGIN_WINDOW):
        return RedirectResponse(url="/?error=rate", status_code=303)

    user = authenticate(student_id, password)
    if user:
        role = user.get("role") or "student"
        request.session["role"] = role
        if role == "teacher":
            ensure_teacher_profile(user)
        else:
            ensure_student_profile(user)
        request.session["authenticated"] = True
        request.session["user_id"] = str(user["id"])
        request.session["user_name"] = user.get("name", str(user["id"]))
        request.session["conversation_id"] = str(uuid.uuid4())
        if role == "teacher":
            return RedirectResponse(url="/teacher", status_code=303)
        return RedirectResponse(url="/", status_code=303)
    return RedirectResponse(url="/?error=auth", status_code=303)


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


@app.get("/api/history")
async def api_history(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    user_id = request.session.get("user_id")
    if not user_id or agent_loop is None:
        return JSONResponse({"messages": []})
    session_key = f"web_user:{user_id}"
    session = agent_loop.sessions.get_or_create(session_key)
    recent = session.get_history(max_messages=30)
    return JSONResponse({"messages": [{"role": m["role"], "content": m["content"]} for m in recent]})


# ---------------------------------------------------------------------------
# Enriched lecture (MinerU pages + enriched JSON context)
# ---------------------------------------------------------------------------

def _lecture_session_key(user_id: str, enriched_id: str) -> str:
    return f"web_user:{user_id}:enriched:{enriched_id}"


@app.get("/api/enriched-catalog")
async def api_enriched_catalog(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return JSONResponse({"items": list_catalog()})


@app.get("/api/enriched/{enriched_id}/state")
async def api_enriched_state(request: Request, enriched_id: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        _, data = load_enriched(enriched_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="enriched not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    items = list(data.get("items") or [])
    items.sort(key=lambda x: int(x.get("page_idx", 0)))
    lecture_stem = data.get("lecture_stem", "")
    pdf = pdf_path_for_lecture(lecture_stem)
    pages_out = []
    for it in items:
        rel = (it.get("image_relative_path") or "").strip()
        pi = int(it.get("page_idx", 0))
        img_url = None
        if rel:
            img_url = f"/api/lecture-image?path={quote(rel, safe='')}"
        pages_out.append({
            "page_idx": pi,
            "image_relative_path": rel,
            "image_url": img_url,
        })

    pdf_url = f"/api/enriched/{quote(enriched_id, safe='')}/pdf" if pdf else None
    return JSONResponse({
        "enriched_id": enriched_id,
        "lecture_stem": lecture_stem,
        "page_count": len(items),
        "pdf_available": pdf is not None,
        "pdf_url": pdf_url,
        "pages": pages_out,
    })


@app.get("/api/lecture-image")
async def api_lecture_image(request: Request, path: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    rel = unquote(path or "").strip()
    if not rel:
        raise HTTPException(status_code=400, detail="missing path")
    try:
        fpath = resolve_safe_mineru_image(rel)
    except PermissionError:
        raise HTTPException(status_code=403, detail="forbidden path")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="not found")

    import mimetypes

    mime, _ = mimetypes.guess_type(str(fpath))
    return FileResponse(fpath, media_type=mime or "image/png")


@app.get("/api/enriched/{enriched_id}/pdf")
async def api_enriched_pdf(request: Request, enriched_id: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        _, data = load_enriched(enriched_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="enriched not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    stem = data.get("lecture_stem", "")
    pdf = pdf_path_for_lecture(stem)
    if not pdf:
        raise HTTPException(status_code=404, detail="pdf not found")
    return FileResponse(pdf, media_type="application/pdf", filename=pdf.name)


@app.get("/api/lecture-history")
async def api_lecture_history(request: Request, enriched_id: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    user_id = request.session.get("user_id")
    if not user_id or agent_loop is None:
        return JSONResponse({"messages": []})
    try:
        load_enriched(enriched_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="enriched not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    session_key = _lecture_session_key(user_id, enriched_id)
    session = agent_loop.sessions.get_or_create(session_key)
    recent = session.get_history(max_messages=30)
    return JSONResponse({"messages": [{"role": m["role"], "content": m["content"]} for m in recent]})


@app.post("/api/lecture-chat")
async def api_lecture_chat(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        body = await request.json()
    except Exception:
        body = {}
    message = (body.get("message") or "").strip()
    enriched_id = (body.get("enriched_id") or "").strip()
    try:
        page_idx = int(body.get("page_idx", 0))
    except (TypeError, ValueError):
        page_idx = 0
    if not message:
        raise HTTPException(status_code=400, detail="Empty message")
    if not enriched_id:
        raise HTTPException(status_code=400, detail="Missing enriched_id")

    user_id = request.session.get("user_id") or str(uuid.uuid4())
    if not _check_rate_limit(_chat_timestamps, user_id, CHAT_RATE_LIMIT, CHAT_WINDOW):
        raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")
    if agent_loop is None:
        raise HTTPException(status_code=503, detail="Agent not available")

    try:
        _, data = load_enriched(enriched_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="enriched not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    sk = _lecture_session_key(user_id, enriched_id)
    _schedule_analytics(user_id, "lecture_chat", sk, message)
    _schedule_student_message_signals(
        user_id,
        _session_role(request),
        sk,
        message,
        "lecture_chat",
    )

    ctx = build_lecture_stub_context(data, page_idx, enriched_catalog_id=enriched_id)
    full = build_lecture_prompt_message(ctx, message)
    session_key = _lecture_session_key(user_id, enriched_id)
    include_trace = bool(body.get("include_agent_trace"))
    try:
        raw = await _process_with_controls(
            full,
            session_key,
            user_id,
            history_user_content=message,
            lecture_enriched_id=enriched_id,
            lecture_page_idx=page_idx,
            timeout_seconds=float(LECTURE_CHAT_TIMEOUT),
            include_agent_trace=include_trace,
        )
        if include_trace and isinstance(raw, tuple):
            text, agent_trace = raw
            return JSONResponse(
                {"response": text or "", "agent_trace": agent_trace}
            )
        return JSONResponse({"response": raw if isinstance(raw, str) else ""})
    except asyncio.TimeoutError:
        return JSONResponse(
            {
                "response": (
                    f"响应超时（已超过 {LECTURE_CHAT_TIMEOUT} 秒）。"
                    "整章笔记等任务轮次多，可缩小范围、分多次提问，"
                    "或设置环境变量 LECTURE_CHAT_TIMEOUT 提高上限。"
                )
            },
            status_code=504,
        )
    except Exception as e:
        logger.exception("Lecture chat error for user %s", user_id)
        return JSONResponse({"response": f"助教处理时出错: {e}"}, status_code=500)


@app.get("/lecture", response_class=HTMLResponse)
async def lecture_page(request: Request):
    if not _is_authenticated(request):
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": request.query_params.get("error"),
        })
    return templates.TemplateResponse("lecture.html", {
        "request": request,
        "name": request.session.get("user_name", "同学"),
        "uid": request.session.get("user_id", ""),
        "is_teacher": _is_teacher_session(request),
    })


# ---------------------------------------------------------------------------
# Slide browser API
# ---------------------------------------------------------------------------

@app.get("/api/slides")
async def api_slides_list(request: Request):
    """List all available PPT files with slide counts."""
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    import json as _json
    index_path = _BASE_DIR.parent / "data" / "processed" / "slide_index.json"
    if not index_path.exists():
        return JSONResponse({"ppts": []})
    data = _json.loads(index_path.read_text(encoding="utf-8"))
    ppt_map: dict = {}
    for s in data:
        name = s.get("source_file", "")
        if name not in ppt_map:
            ppt_map[name] = {"name": name, "slide_count": 0}
        ppt_map[name]["slide_count"] += 1
    return JSONResponse({"ppts": list(ppt_map.values())})


@app.get("/api/slides/{ppt_name}")
async def api_slides_detail(request: Request, ppt_name: str):
    """Get all slides for a specific PPT file."""
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    import json as _json
    index_path = _BASE_DIR.parent / "data" / "processed" / "slide_index.json"
    if not index_path.exists():
        return JSONResponse({"slides": []})
    data = _json.loads(index_path.read_text(encoding="utf-8"))
    slides = [
        {
            "slide_number": s["slide_number"],
            "title": s.get("title", ""),
            "image_url": f"/{s['image_path']}" if s.get("image_path") else None,
        }
        for s in data
        if ppt_name.lower() in s.get("source_file", "").lower()
    ]
    return JSONResponse({"ppt_name": ppt_name, "slides": slides})


# ---------------------------------------------------------------------------
# Chat endpoints
# ---------------------------------------------------------------------------

async def _process_with_controls(
    message: str,
    session_key: str,
    user_id: str,
    *,
    history_user_content: str | None = None,
    lecture_enriched_id: str | None = None,
    lecture_page_idx: int | None = None,
    timeout_seconds: float | None = None,
    include_agent_trace: bool = False,
) -> str | tuple[str, list[Any]]:
    """Run agent_loop.process_direct with semaphore + timeout."""
    deadline = float(timeout_seconds if timeout_seconds is not None else REQUEST_TIMEOUT)
    async with _llm_semaphore:
        return await asyncio.wait_for(
            agent_loop.process_direct(
                content=message,
                session_key=session_key,
                channel="web",
                chat_id=user_id,
                history_user_content=history_user_content,
                lecture_enriched_id=lecture_enriched_id,
                lecture_page_idx=lecture_page_idx,
                include_agent_trace=include_agent_trace,
            ),
            timeout=deadline,
        )


@app.post("/api/chat")
async def api_chat(request: Request):
    """Non-streaming chat endpoint (backward compatible)."""
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        body = await request.json()
    except Exception:
        body = {}
    if "message" not in body:
        raise HTTPException(status_code=400, detail="Missing 'message' in body")
    message = (body.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Empty message")

    user_id = request.session.get("user_id") or str(uuid.uuid4())

    if not _check_rate_limit(_chat_timestamps, user_id, CHAT_RATE_LIMIT, CHAT_WINDOW):
        raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")

    if agent_loop is None:
        raise HTTPException(status_code=503, detail="Agent not available; check server config")

    session_key = f"web_user:{user_id}"
    _schedule_analytics(user_id, "chat", session_key, message)
    _schedule_student_message_signals(
        user_id,
        _session_role(request),
        session_key,
        message,
        "chat",
    )
    try:
        response = await _process_with_controls(message, session_key, user_id)
        return JSONResponse({"response": response or ""})
    except asyncio.TimeoutError:
        return JSONResponse({"response": "响应超时，请重试。"}, status_code=504)
    except Exception as e:
        logger.exception("Chat error for user %s", user_id)
        return JSONResponse({"response": f"助教处理时出错: {e}"}, status_code=500)


@app.post("/api/chat/stream")
async def api_chat_stream(request: Request):
    """SSE streaming endpoint — sends heartbeats to keep connection alive."""
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        body = await request.json()
    except Exception:
        body = {}
    message = (body.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Empty message")

    user_id = request.session.get("user_id") or str(uuid.uuid4())

    if not _check_rate_limit(_chat_timestamps, user_id, CHAT_RATE_LIMIT, CHAT_WINDOW):
        raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")

    if agent_loop is None:
        raise HTTPException(status_code=503, detail="Agent not available")

    session_key = f"web_user:{user_id}"
    _schedule_analytics(user_id, "chat_stream", session_key, message)
    _schedule_student_message_signals(
        user_id,
        _session_role(request),
        session_key,
        message,
        "chat_stream",
    )

    async def event_stream():
        yield _sse_line("status", "正在思考...")

        task = asyncio.create_task(
            _process_with_controls(message, session_key, user_id)
        )

        while not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=3.0)
            except asyncio.TimeoutError:
                yield _sse_line("heartbeat", "")
            except Exception:
                break

        try:
            response = task.result()
            yield _sse_line("message", response or "")
        except asyncio.TimeoutError:
            yield _sse_line("error", "响应超时，请重试")
        except Exception as e:
            logger.exception("Stream error for user %s", user_id)
            yield _sse_line("error", f"处理出错: {e}")

        yield _sse_line("done", "")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse_line(event_type: str, content: str) -> str:
    payload = json.dumps({"type": event_type, "content": content}, ensure_ascii=False)
    return f"data: {payload}\n\n"


# ---------------------------------------------------------------------------
# Teacher dashboard & APIs
# ---------------------------------------------------------------------------


@app.get("/teacher", response_class=HTMLResponse)
async def teacher_dashboard(request: Request):
    if not _is_authenticated(request):
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": request.query_params.get("error"),
        })
    if _session_role(request) != "teacher":
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse("teacher.html", {
        "request": request,
        "name": request.session.get("user_name", "教师"),
        "uid": request.session.get("user_id", ""),
    })


@app.get("/api/teacher/meta")
async def api_teacher_meta(request: Request):
    _require_teacher(request)
    return JSONResponse({
        "course_id": COURSE_ID,
        "material_kinds": [
            {"id": k, "label": MATERIAL_KIND_LABELS.get(k, k)}
            for k in sorted(SUPPORTED_MATERIAL_KINDS)
        ],
    })


@app.post("/api/teacher/materials")
async def api_teacher_materials(
    request: Request,
    file: UploadFile = File(...),
    kind: str = Form("pdf_book"),
):
    _require_teacher(request)
    if kind not in SUPPORTED_MATERIAL_KINDS:
        return JSONResponse(
            {"detail": "unsupported kind", "supported": sorted(SUPPORTED_MATERIAL_KINDS)},
            status_code=501,
        )
    name = (file.filename or "").strip()
    if not name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="仅支持 PDF 文件")
    raw = await file.read()
    max_b = TEACHER_UPLOAD_MAX_MB * 1024 * 1024
    if len(raw) > max_b:
        raise HTTPException(status_code=400, detail=f"文件超过 {TEACHER_UPLOAD_MAX_MB} MB 限制")
    job_id = str(uuid.uuid4())
    dest_dir = _teacher_upload_root() / job_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "original.pdf"
    dest.write_bytes(raw)
    uid = str(request.session.get("user_id", ""))
    conn = get_course_conn()
    course_db.job_create(
        conn,
        course_id=COURSE_ID,
        filename=name or "upload.pdf",
        kind=kind,
        created_by=uid,
        storage_path=str(dest.resolve()),
        job_id=job_id,
    )
    asyncio.create_task(_run_single_material_job(job_id))
    return JSONResponse({"job_id": job_id, "status": "queued"})


@app.get("/api/teacher/jobs")
async def api_teacher_jobs(request: Request):
    _require_teacher(request)
    conn = get_course_conn()
    jobs = course_db.job_list(conn, COURSE_ID)
    return JSONResponse({"jobs": jobs})


@app.get("/api/teacher/notices")
async def api_teacher_notices_list(
    request: Request, unread_only: bool = False, limit: int = 50
):
    _require_teacher(request)
    from nanobot.agent.tools.teacher_inbox_db import (
        init_notices_schema,
        notice_count_unread,
        notice_list,
    )

    conn = get_course_conn()
    init_notices_schema(conn)
    lim = max(1, min(int(limit), 100))
    rows = notice_list(conn, COURSE_ID, unread_only=unread_only, limit=lim)
    unread_total = notice_count_unread(conn, COURSE_ID)
    users = load_users()
    name_by_id = {str(u["id"]): u.get("name", u["id"]) for u in users.values()}
    for r in rows:
        r["student_name"] = name_by_id.get(str(r["student_id"]), r["student_id"])
    return JSONResponse({"items": rows, "unread_total": unread_total})


@app.patch("/api/teacher/notices/{notice_id}")
async def api_teacher_notices_patch(request: Request, notice_id: int):
    _require_teacher(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    status = (body.get("status") or "").strip().lower()
    if status not in ("unread", "read", "done", "archived"):
        raise HTTPException(status_code=400, detail="status 须为 unread|read|done|archived")
    from nanobot.agent.tools.teacher_inbox_db import (
        init_notices_schema,
        notice_update_status,
        rewrite_teacher_inbox_markdown,
    )

    conn = get_course_conn()
    init_notices_schema(conn)
    n = notice_update_status(conn, notice_id, COURSE_ID, status)
    if n == 0:
        raise HTTPException(status_code=404, detail="记录不存在")
    rewrite_teacher_inbox_markdown(conn, COURSE_ID, _REPO_ROOT)
    return JSONResponse({"ok": True})


@app.post("/api/teacher/stats-jobs")
async def api_teacher_stats_jobs_create(request: Request):
    """不经过对话，直接排队后台统计（与 start_background_stats_job 等价）。"""
    _require_teacher(request)
    uid = str(request.session.get("user_id", ""))
    if not uid:
        raise HTTPException(status_code=400, detail="无用户")
    job_id = str(uuid.uuid4())
    conn = get_course_conn()
    course_db.stats_job_create(
        conn,
        job_id=job_id,
        course_id=COURSE_ID,
        teacher_id=uid,
        kind="class_overview",
    )

    def _run():
        from web_app.teacher_stats_jobs import run_teacher_stats_job

        run_teacher_stats_job(job_id, _REPO_ROOT, COURSE_ID)

    threading.Thread(target=_run, daemon=True).start()
    return JSONResponse({"ok": True, "job_id": job_id})


@app.get("/api/teacher/stats-jobs")
async def api_teacher_stats_jobs_list(request: Request, limit: int = 30):
    _require_teacher(request)
    uid = str(request.session.get("user_id", ""))
    conn = get_course_conn()
    jobs = course_db.stats_job_list(conn, COURSE_ID, uid, limit=max(1, min(int(limit), 50)))
    return JSONResponse({"jobs": jobs})


@app.get("/api/teacher/stats-jobs/{job_id}")
async def api_teacher_stats_job_detail(request: Request, job_id: str):
    _require_teacher(request)
    uid = str(request.session.get("user_id", ""))
    conn = get_course_conn()
    row = course_db.stats_job_get(conn, job_id)
    if not row or str(row.get("teacher_id")) != uid:
        raise HTTPException(status_code=404, detail="任务不存在")
    return JSONResponse(
        {
            "id": row["id"],
            "kind": row.get("kind"),
            "status": row.get("status"),
            "error": row.get("error"),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
            "result_markdown": row.get("result_markdown") or "",
        }
    )


@app.get("/api/teacher/stats/summary")
async def api_teacher_stats_summary(request: Request):
    _require_teacher(request)
    conn = get_course_conn()
    summary = course_db.analytics_summary(conn, COURSE_ID)
    return JSONResponse(summary)


@app.get("/api/teacher/stats/export.csv")
async def api_teacher_stats_export_csv(request: Request):
    _require_teacher(request)

    def build_csv() -> str:
        conn = course_db.connect(_REPO_ROOT)
        course_db.init_schema(conn)
        try:
            out = StringIO()
            w = csv.writer(out)
            w.writerow(["ts_iso", "user_id", "event", "session_key", "message_len", "text_preview"])
            for row in course_db.analytics_events_iter_csv(conn, COURSE_ID):
                ts, uid, ev, sk, ml, tp = row
                iso = datetime.fromtimestamp(ts).isoformat()
                w.writerow([iso, uid, ev, sk or "", ml, (tp or "").replace("\n", " ")])
            return "\ufeff" + out.getvalue()
        finally:
            conn.close()

    payload = await asyncio.to_thread(build_csv)
    return Response(
        content=payload.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="course_analytics.csv"',
        },
    )


@app.get("/api/teacher/reminders")
async def api_teacher_reminders_list(request: Request, include_resolved: bool = False):
    _require_teacher(request)
    conn = get_course_conn()
    items = course_db.reminder_list(conn, COURSE_ID, include_resolved=include_resolved)
    return JSONResponse({"reminders": items})


@app.post("/api/teacher/reminders")
async def api_teacher_reminders_create(request: Request):
    _require_teacher(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    sid = (body.get("student_id") or "").strip()
    text = (body.get("body") or "").strip()
    if not sid or not text:
        raise HTTPException(status_code=400, detail="需要 student_id 与 body")
    conn = get_course_conn()
    rid = course_db.reminder_create(
        conn, course_id=COURSE_ID, student_id=sid, body=text, source="manual"
    )
    return JSONResponse({"id": rid})


@app.patch("/api/teacher/reminders/{reminder_id}")
async def api_teacher_reminders_patch(request: Request, reminder_id: int):
    _require_teacher(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    conn = get_course_conn()
    if "resolved" in body:
        course_db.reminder_set_resolved(conn, reminder_id, bool(body["resolved"]))
    return JSONResponse({"ok": True})


@app.delete("/api/teacher/reminders/{reminder_id}")
async def api_teacher_reminders_delete(request: Request, reminder_id: int):
    _require_teacher(request)
    conn = get_course_conn()
    course_db.reminder_delete(conn, reminder_id)
    return JSONResponse({"ok": True})


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8765)
