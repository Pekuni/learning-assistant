# 助教 Web 应用

FastAPI Web 界面，学生通过学号 + 密码登录后与 AI 助教对话。

## 依赖

- 已安装并配置 **nanobot** 与 **knowledge**（确保可 `import nanobot`、`import knowledge`）。
- 在项目根目录 `learning_assistant/` 下执行以下步骤。

### 1. 安装 Web 依赖

```bash
pip install -r web_app/requirements.txt
```

### 2. 安装 nanobot 与 knowledge（若尚未安装）

```bash
pip install -e nanobot
pip install -e .
```

并完成 `.nanobot/config.json` 的 API 配置。

## 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `WEB_APP_SECRET` | Session 签名密钥（建议随机字符串） | 随机生成 |
| `MAX_CONCURRENT_LLM` | 最大并发 LLM 请求数 | `20` |
| `REQUEST_TIMEOUT` | 单次请求超时秒数 | `120` |
| `LOGIN_MAX_ATTEMPTS` | 5 分钟内最大登录尝试次数 | `5` |
| `CHAT_RATE_LIMIT` | 每用户每分钟消息上限 | `10` |

生产环境**必须**设置 `WEB_APP_SECRET`，否则每次重启 Session 失效。

## 认证方式

使用 `.nanobot/students/users.jsonl` 中的学号 + 密码认证。每行一条 JSON：

```json
{"id": "2024001", "password": "...", "name": "张三", "class": "计科1班"}
```

首次启动时，若安装了 `bcrypt`，明文密码会自动迁移为哈希。

## 运行

在**项目根目录** `learning_assistant/` 下执行：

```bash
uvicorn web_app.main:app --host 0.0.0.0 --port 8765
```

- 本机访问：http://127.0.0.1:8765
- 局域网访问：http://本机IP:8765

### 多人并发（50+ 学生）

```bash
uvicorn web_app.main:app --host 0.0.0.0 --port 8765 --workers 4
```

并发控制通过以下机制实现：
- `asyncio.Semaphore` 限制同时进行的 LLM 调用数（默认 20）
- 每用户频率限制（默认 10 条/分钟）
- 请求超时（默认 120 秒）
- SSE 流式端点 `/api/chat/stream` 通过心跳保持长连接

## 外网访问

使用 ngrok 等内网穿透：

```bash
ngrok http 8765
```

使用给出的 HTTPS 地址即可从外网访问。

## 路由说明

| 路由 | 方法 | 说明 |
|------|------|------|
| `/` | GET | 未登录显示登录页，已登录显示对话页 |
| `/lecture` | GET | 讲义学习：选择 enriched 讲义、按页浏览、侧栏对话（绑定 `enriched_lecture_read`） |
| `/teacher` | GET | 教师工作台（需教师账号） |
| `/login` | POST | 学号+密码认证，成功写 Session 并重定向 |
| `/logout` | GET | 清除 Session 并重定向到登录页 |
| `/api/history` | GET | 获取当前学生的历史对话 |
| `/api/enriched-catalog` | GET | 可选讲义列表（enriched） |
| `/api/lecture-chat` | POST | 讲义页对话（需 `enriched_id` 等） |
| `/api/chat` | POST | JSON `{"message": "..."}` → `{"response": "..."}` |
| `/api/chat/stream` | POST | SSE 流式响应（推荐，支持心跳保活） |
| `/static/**` | GET | 静态资源（CSS / JS） |

未登录调用 API 返回 401，请求过于频繁返回 429。

数据前处理、向量化与启动顺序见项目根目录 **[docs/END_TO_END_GUIDE.md](../docs/END_TO_END_GUIDE.md)**。
