---
name: summarize
description: 总结或提取来自网址、播客和本地文件的文本/转录内容（作为“转录此 YouTube/视频”需求的优质兜底方案）。
homepage: https://summarize.sh
metadata: {"nanobot":{"emoji":"🧾","requires":{"bins":["summarize"]},"install":[{"id":"brew","kind":"brew","formula":"steipete/tap/summarize","bins":["summarize"],"label":"安装 summarize（brew）"}]}}
---

# 内容总结（Summarize）

快速总结网址、本地文件和 YouTube 链接的命令行工具。

## 使用场景（触发关键词）

当用户提出以下任一需求时，立即使用本技能：
- “使用 summarize.sh”
- “这个链接/视频讲了什么？”
- “总结这个网址/文章”
- “转录这个 YouTube/视频”（尽最大努力提取转录文本；无需安装 `yt-dlp`）

## 快速开始

```bash
summarize "https://example.com" --model google/gemini-3-flash-preview
summarize "/path/to/file.pdf" --model google/gemini-3-flash-preview
summarize "https://youtu.be/dQw4w9WgXcQ" --youtube auto
```

## YouTube：总结 vs 转录

提取纯转录文本（仅支持网址）：

```bash
summarize "https://youtu.be/dQw4w9WgXcQ" --youtube auto --extract-only
```

若用户要求转录但内容篇幅极大，先返回精简版总结，再询问需要展开的章节/时间范围。

## 模型与密钥

为所选服务商配置 API 密钥：
- OpenAI：`OPENAI_API_KEY`
- Anthropic：`ANTHROPIC_API_KEY`
- xAI：`XAI_API_KEY`
- Google：`GEMINI_API_KEY`（别名：`GOOGLE_GENERATIVE_AI_API_KEY`、`GOOGLE_API_KEY`）

未指定模型时，默认使用 `google/gemini-3-flash-preview`。

## 实用参数

- `--length short|medium|long|xl|xxl|<字符数>`：指定总结长度
- `--max-output-tokens <数量>`：设置输出最大 Token 数
- `--extract-only`：仅提取原文（仅支持网址）
- `--json`：输出机器可读的 JSON 格式
- `--firecrawl auto|off|always`：兜底提取方案（自动/关闭/始终启用）
- `--youtube auto`：YouTube 处理（若配置 `APIFY_API_TOKEN` 则使用 Apify 兜底）

## 配置

可选配置文件路径：`~/.summarize/config.json`

```json
{ "model": "openai/gpt-5.2" }
```

可选扩展服务：
- `FIRECRAWL_API_KEY`：用于提取被屏蔽网站的内容
- `APIFY_API_TOKEN`：作为 YouTube 转录的兜底方案
