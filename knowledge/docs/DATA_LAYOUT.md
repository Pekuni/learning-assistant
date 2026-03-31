# `data/` 目录规约（学习助手 / RAG）

约定**谁生成、谁只读**，避免手工改坏流水线产物。

## 顶层结构


| 路径                                      | 职责                                                                     | 写入方                                           |
| --------------------------------------- | ---------------------------------------------------------------------- | --------------------------------------------- |
| `data/sources/textbooks/<book_id>/raw/`  | **推荐**：按书分批放源文件，配合 `ingest --book-id`                                   | 人工维护                                        |
| `data/sources/lectures/<id>/raw/`        | **可选**：按讲座 id 组织原始课件（与 `data/pdfs` 二选一或并存）                              | 人工维护                                        |
| `data/raw/textbooks/<book_id>/raw/`      | **与你当前布局一致**：教科书源文件，与 `sources/textbooks` 同等参与 `scan-sources` / `ingest-changed-sources` | 人工维护                                        |
| `data/raw/ppt/<id>/raw/`                 | **课件 PDF 池**：扫描为 `lecture`，`ingest` 时 `--book-id` 用目录名 `<id>`                     | 人工维护                                        |
| `data/raw/transcripts/`                  | 原始字稿**备份区**（可选）；对齐工具默认使用 `data/transcripts/`                         | 人工维护                                        |
| `data/metadata/sources_registry.sqlite`  | **资料根目录登记**（非文件内容）：`python -m knowledge data-sources sync` 更新          | CLI / 人工 `add`                                |
| `data/bookrl/`、`data/pdfs/` 等           | **源文档**：课本 md、课程 PDF/PPT（可再分子目录）                                       | 人工维护 / 课程发布                                   |
| `data/raw/ppt/`                         | **原始讲义 PDF**（未分页）                                                        | 人工放入；供 `lecture-chain render-pdf` 等        |
| `data/processed/ppt/<stem>/`            | **讲义 bundle**：分页 `pages/`、`page_index.json`、**`<stem>.enriched.json`（统一 schema，Phase1 即有；对齐/LLM 可选）** | `lecture-chain`                                  |
| `data/pdfs/_mineru_out/<lecture_stem>/` | MinerU 解析输出（页图、`page_index.json`、中间 md/json）                           | MinerU；亦可作为 scaffold 的页图来源              |
| `data/transcripts/`                     | **语音与字稿对齐（可选）**：原始字稿、`*alignment.json`；**旧版** `enriched/*.enriched.json`（兼容；新讲义以 `processed/ppt` 为主） | 对齐工具、`lecture-chain`、`merge-enriched`、`export-enriched-lecture` |
| `data/processed/`                       | **流水线产物**：`split_chunks.json`、根目录 **`cleaned_chunks.json`**（由单批 ingest 或 **`merge-corpus`** 生成）、`corpus/textbook/`、`corpus/lecture/`、`source_state.json`、`bm25_chunks.json` | `ingest --llm-clean`、`merge-corpus`、`merge-enriched`、`index`、`scan-sources --mark-seen` |
| `data/processed/textbooks/work/`        | **课本链 Phase0**：按页码导出的子 PDF（`<stem>_p<range>.pdf`），避免污染 `raw` | `python -m knowledge textbook-chain subset-pdf` |
| `data/processed/textbooks/_mineru_out/<stem>/` | **课本链 Phase1**：MinerU 输出（如 `hybrid_auto/*.md`、图片）；**Phase2** 同目录 `image_captions.json` | `textbook-chain mineru` / `run-md-pipeline`；`caption-images` |
| `data/processed/textbooks/complete/`    | **课本链 Phase3**：`<stem>-Complete.md`（图已内联为图注段落） | `textbook-chain inline-md` / `run-md-pipeline` |
| `data/processed/corpus/textbook/`       | **`ingest --book-id`**：`split_<id>.json`、`cleaned_<id>.json`（旧版 **`textbooks/chunks/`** 仍可由 `merge-corpus` 读取） | `ingest --llm-clean --book-id` |
| `data/processed/corpus/lecture/`        | 每份 enriched 讲义一个与 structured chunk 同形的 JSON | `export-enriched-lecture`；**`merge-enriched`** 默认会先写此处再合并 |
| `data/processed/textbooks/clean-result/` | **可选副本**：从 `corpus/textbook/cleaned_<book_id>.json`（或旧路径）复制，便于教师查阅 | `textbook-chain sync-clean-result` |
| `data/vector_db/`                       | Chroma 持久化                                                             | `python -m knowledge index`                   |
| `data/course/`                          | 课程运行数据（默认 SQLite：`rl_assistant.sqlite`；可用 `COURSE_SQLITE_PATH` 覆盖）       | Web / 脚本                                      |
| `.nanobot/workspace/memory/teachers/<teacher_id>/` | 教师 workspace：`TEACHER_INBOX.md`、`reports/`、`course/internal_ux_signals.jsonl`（见环境变量） | Web / nanobot                                   |


## 推荐工作流（RAG）

1. 源 md/pdf 放入 `data/pdfs` 或 `data/bookrl`，或按书放入 `data/sources/textbooks/<book_id>/raw/`（或通过 `KNOWLEDGE_DOCS_DIR` / `--docs-dir` 指定）。
2. **单批全局**：`python -m knowledge ingest --llm-clean` → 根目录 `cleaned_chunks.json`；再 **`python -m knowledge index`** 建向量库（**`ingest --index` 已移除**）。
3. **多本书分批**：对每本书  
   `python -m knowledge ingest --llm-clean --book-id <book_id> --docs-dir ...`  
   写入 `processed/corpus/textbook/cleaned_<book_id>.json`；全部书跑完后执行 **`python -m knowledge merge-corpus`** 生成根目录 `cleaned_chunks.json`（`merge-cleaned-books` 为兼容别名；旧版 `by_book/` 仍可被合并）。
4. 若有 enriched 讲义：默认 **`python -m knowledge merge-enriched`**（导出 `corpus/lecture/*.json` 并 `merge-corpus`）；或分步 `export-enriched-lecture` → `merge-corpus`；然后 **`python -m knowledge index`**。`merge-enriched --legacy` 仍可直接改 `cleaned_chunks.json`。
5. **人工目录增量**：`data/sources/.../raw` 下增删改文件后，可先 `python -m knowledge scan-sources` 查看相对 `source_state.json` 的变更；处理完后 `scan-sources --mark-seen` 更新指纹。也可 `python -m knowledge ingest-changed-sources [--index]` 仅对变更目录跑 ingest；有变更且非 dry-run 时会尝试合并语料。**教师端 Web 上传的 PDF** 由后台任务直接增量写入索引，**不经过** `scan-sources`。
6. **重建向量库**若需避免重复 id：删除 `data/vector_db` 下对应 collection 或整目录后再 `index`（当前 `index` 为追加写入，重复跑会叠加入库）。

## `cleaned_chunks.json` 单条形状

见 [knowledge/schema/structured_chunk.md](../schema/structured_chunk.md)。核心字段：`centext`、`description`、`metadata.chunk_id`、`metadata.corpus`、`metadata.slide_image_path`（讲义页图，相对仓库根）。

## 环境变量（节选）

- `KNOWLEDGE_DATA_DIR`：默认 `data`
- `KNOWLEDGE_DOCS_DIR` / `PDF_DATA_DIR`： ingest 源目录
- `CHROMA_DB_DIR` / `KNOWLEDGE_CHROMA_DIR`：向量库路径
- `COURSE_SQLITE_PATH`：课程 SQLite 文件路径（相对项目根或绝对路径）；不设则 `data/course/rl_assistant.sqlite`
- `DEFAULT_TEACHER_ID`：设置时，`TEACHER_INBOX.md`、体验信号 `internal_ux_signals.jsonl`、默认 RAG 评测报告等落到 `.nanobot/workspace/memory/teachers/<id>/` 下对应子路径
- `TEACHER_INBOX_MARKDOWN`：显式指定收件箱 md 路径时优先于上述默认

## 另见

- 端到端操作步骤（课本 / 讲义 / 语音 / 向量化 / Web）：[docs/END_TO_END_GUIDE.md](../../docs/END_TO_END_GUIDE.md)

