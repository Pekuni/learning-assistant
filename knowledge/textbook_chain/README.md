# `textbook_chain` 课本 PDF → 完整 Markdown

将 **PDF**（v1 仅支持 PDF；Word 请先另存 PDF）经可选页码裁剪、MinerU、视觉图注、替换 `![](...)` 后，得到 **`data/processed/textbooks/complete/<stem>-Complete.md`**，再交给现有 `ingest --llm-clean` 做清洗与分块。

## 目录约定

| 路径 | 内容 |
|------|------|
| `data/raw/textbooks/` | 原始 PDF（教师放入） |
| `data/processed/textbooks/work/` | Phase0 子集 PDF（`*_p*.pdf`） |
| `data/processed/textbooks/_mineru_out/<stem>/` | MinerU 输出（含 `hybrid_auto/`、`image_captions.json`） |
| `data/processed/textbooks/complete/` | 插图已替换为文字的 `<stem>-Complete.md` |
| `data/processed/textbooks/clean-result/` | 可选：复制 `corpus/textbook/cleaned_*.json` 副本 |

## 阶段与命令

```text
[可选] subset-pdf → mineru → caption-images → inline-md →（下游）ingest --llm-clean → merge-corpus → index
```

```bash
# Phase0：按 1-based 页码导出子 PDF（去掉致谢等）
python -m knowledge textbook-chain subset-pdf --stem Lecture-5-MC --pdf data/raw/textbooks/Lecture-5-MC.pdf --pages 10-200

# Phase1：MinerU（输出到 _mineru_out/<stem>/；子集 PDF 务必传 --stem 为书名）
python -m knowledge textbook-chain mineru --pdf data/processed/textbooks/work/Lecture-5-MC_p10-200.pdf --stem Lecture-5-MC

# 或直接对整本 PDF：
python -m knowledge textbook-chain mineru --pdf data/raw/textbooks/Lecture-5-MC.pdf

# Phase2：ARK 视觉描述图片 → image_captions.json（默认把插图前后各 3 行 md 一并送入 prompt，可用 --caption-context-lines 调整）
python -m knowledge textbook-chain caption-images --stem Lecture-5-MC --resume

# Phase3：替换 md 内图片链接 → complete/<stem>-Complete.md
python -m knowledge textbook-chain inline-md --stem Lecture-5-MC

# 一键（含页码裁剪时）
python -m knowledge textbook-chain run-md-pipeline --stem Lecture-5-MC --pdf data/raw/textbooks/Lecture-5-MC.pdf --pages 10-200
```

## 下游：清洗与 chunks

```bash
python -m knowledge ingest --llm-clean --book-id Lecture-5-MC --docs-dir data/processed/textbooks/complete
python -m knowledge merge-corpus
# 可选：把本书 cleaned JSON 复制到 clean-result
python -m knowledge textbook-chain sync-clean-result --book-id Lecture-5-MC
python -m knowledge index
```

### MinerU：云端 API 与本机 CLI

- **云端（推荐）**：在环境中设置 **`MINERU_API`**（官网申请的 Token，与文档中的 Bearer 一致）。Phase1 将走 `mineru.net` 的 **`/file-urls/batch`** 本地上传 → 轮询 → 下载 zip，**无需本机安装 `mineru` CLI**。
  - 可选：`MINERU_API_TOKEN`（与 `MINERU_API` 二选一）、`MINERU_MODEL_VERSION`（默认 `vlm`）、`MINERU_API_BASE`（默认 `https://mineru.net/api/v4`）。
  - 仅云端支持的页码裁剪：`mineru --page-ranges "10-200"`；若已用 `subset-pdf` 或 `run-md-pipeline --pages`，则不再向云端传 `page_ranges`。
- **本机 CLI**：未设置 Token，或设置 **`MINERU_FORCE_LOCAL=1`**，或使用命令行 **`--local-mineru`** 时，仍调用本机 `mineru`（与全局 `ingest` 相同）。

其它：`ARK_API_KEY`（Phase2）、与全局 ingest 相同的 LLM 配置。Phase2 默认取插图在 md 中**前后各 3 行**正文作为语境；可用环境变量 `TEXTBOOK_CAPTION_CONTEXT_LINES`（前后相同）或 `TEXTBOOK_CAPTION_CONTEXT_BEFORE` / `TEXTBOOK_CAPTION_CONTEXT_AFTER` 覆盖，或用 CLI `--caption-context-lines` / `--caption-context-before` / `--caption-context-after`；设为 `0` 则不加语境。**多张图紧挨**时，上下文中非当前图的 `![](...)` 会被替换为「邻图」占位，并在 prompt 中提示模型只描述当前传入的这一张图。

## 模块文件

- `paths.py`：路径常量  
- `phase0_pdf_subset.py`：PyMuPDF 子集  
- `phase1_mineru.py`：云端 `mineru_cloud` 或 `convert_to_md`  
- `mineru_cloud.py`：官网 API 上传/轮询/解压  
- `phase2_image_caption.py`：图路径 → caption（`knowledge.llm.vision_image`）  
- `phase3_md_inline.py`：写 `complete/*-Complete.md`  
- `md_discovery.py`：定位 `hybrid_auto/<stem>.md`  
- `sync_clean_result.py`：复制 `corpus/textbook`（或旧版 `textbooks/chunks`、`by_book`）→ `clean-result`
