# `lecture_chain` 讲义多模态流水线

将课程页图（`page_*.png`）与可选的逐页字稿对齐结果，加工成 **`*.enriched.json`**：每页含幻灯片视觉描述、原始口述（可选）、清洗稿与教学讲解。

### 数据目录约定（PPT 讲义）：`data/processed/ppt/<stem>/` 为唯一讲义 bundle

**原则**：先有 PPT（分页图），才有可选字稿；**统一 schema 的落盘实例**始终是同目录下的 `<stem>.enriched.json` — Phase1（scaffold）生成完整 JSON 结构（`version`、`items`、`transcript_status=pending` 等），之后无论是否跑 vision / sync-alignment / llm，都在**同一文件**上增量更新，不要求做过对齐。

| 内容 | 路径 |
|------|------|
| 原始 PDF（未处理） | `data/raw/ppt/<名称>.pdf` |
| 分页 PNG + `page_index.json` | `data/processed/ppt/<stem>/pages/`、`data/processed/ppt/<stem>/page_index.json` |
| **统一 schema（enriched JSON）** | `data/processed/ppt/<stem>/<stem>.enriched.json`（Phase1 起即有；后续阶段可选） |
| 字稿对齐 JSON（**可选**） | 通常 `data/transcripts/alignments/*.alignment.json`；仅在有字稿且需按页绑定时使用 |

合并进 RAG 时，`merge-enriched` / `export-enriched-lecture` **默认**会扫描 `data/processed/ppt/**/*.enriched.json` 与 `data/transcripts/enriched/*.enriched.json`；同一 `enriched_id` **以 `processed/ppt` 为准**（新链路优先）。默认流程会写出 **`processed/corpus/lecture/<id>.json`** 再经 **`merge-corpus`** 汇总为根目录 **`cleaned_chunks.json`**。路径解析见 `knowledge/ingest/enriched_locations.py`。

---

## 一、目录内各文件职责

| 文件 | 作用 |
|------|------|
| `phase0_render_pdf.py` | **Phase 0**：把讲义 PDF 按页渲染成 PNG；内部调用 `knowledge.ingest.pdf_page_render.render_pdf_pages_to_png`（实现不在本目录，便于别处复用）。默认输出到 `data/processed/ppt/<PDF stem>/pages/`，文件名为 **0 基** 页码的 `page_000.png` 形式（可用 `--pattern` 改格式，须仍为 `page_*.png` 等与 `phase1_scaffold` 一致的模式）。依赖 **PyMuPDF**（`pip install pymupdf`，已列入项目 `pyproject.toml`）。 |
| `schema.py` | Enriched JSON 版本号、`transcript_status`（含 `pending`）、从 alignment 元数据推断状态的 `infer_transcript_status_from_annotation`、空页模板 `new_empty_item` 与顶层 `new_payload`。 |
| `io_utils.py` | 相对路径 POSIX 化、JSON 原子写入、`items` 按 `page_idx` 排序合并。 |
| `slide_vision.py` | 调用火山方舟（豆包）视觉模型，生成单页 `slide_description`；含重试逻辑。 |
| `llm_text.py` | DeepSeek 清洗口述 + 教学讲解；`build_prior_context_block` 构造前若干页摘要；`effective_llm_status` 将 **`pending` 且无 `raw_annotation`** 视为与「无稿」等价；`enrich_clean_and_teach` / `llm_phase_done`。 |
| `phase1_scaffold.py` | 扫描 `pages` 目录下 `page_*.png`（及 jpg/webp），生成初始 enriched：**字稿与视觉为空**，`transcript_status=pending`。默认写入路径由 CLI 使用 `enriched_locations.default_scaffold_enriched_path` 决定（`data/processed/ppt/<stem>/<stem>.enriched.json`）。 |
| `phase2_vision.py` | 读取已有 enriched，逐页调视觉 API，写入 `slide_description`，更新 `pipeline_stage`。 |
| `phase2_sync.py` | 读取 **alignment v2**，把每页 `annotation` 写入 `raw_annotation`，并重算 `transcript_status`（`ok` / `partial` / `missing` / `skipped`）。 |
| `phase3_llm.py` | 按页调用 DeepSeek：依赖已有 `slide_description`；支持 `--context-pages` 注入前 N 页摘要。 |
| `__init__.py` | 导出各阶段入口函数及 `run_all`（vision → 可选 sync → llm）。 |

CLI 入口在仓库根通过 **`python -m knowledge lecture-chain …`** 调用上述阶段（见下文命令示例）。

---

## 二、一键：从 `data/raw/ppt` 批量处理（无字稿）

将新 PDF 放入 **`data/raw/ppt/`**（或子目录，需加 `--recursive`）后，在项目根执行：

```bash
python -m knowledge lecture-chain batch-from-raw --dry-run
python -m knowledge lecture-chain batch-from-raw
```

或：

```bash
python scripts/lecture_batch_from_raw.py --dry-run
python scripts/lecture_batch_from_raw.py
```

- **默认**：只扫描 `data/raw/ppt/*.pdf`（不递归）；若 **`data/processed/ppt/<stem>/<stem>.enriched.json` 已存在**则跳过（视为已跑过）。  
- **`--recursive`**：递归子目录中的 `*.pdf`；同名冲突时用路径区分 stem（如 `a__foo`）。  
- **`--force`**：即使已有 enriched 也整链重跑（重新渲染页图、覆盖 scaffold、再 vision + llm）。  
- **不包含** `sync-alignment`；有字稿后再单独跑 `sync-alignment` / `run-all -a ...`。

常用参数：`--dpi`、`--context-pages`、`--vision-resume`、`--llm-resume`、`--fail-fast`。

---

## 三、推荐运行顺序（逻辑顺序）

```text
[可选] render-pdf → scaffold → vision → [可选] sync-alignment → llm →（下游）merge-enriched（或 export-enriched-lecture + merge-corpus）→ index
```

- **render-pdf**（Phase 0）：从 **PDF** 生成页图。若你已有 MinerU/`render-pages` 产出的 `page_*.png`，可跳过。  
  示例（输入 `data/raw/ppt/Lecture3-MDP.pdf`，输出 `data/processed/ppt/Lecture3-MDP/pages/`）：  
  `python -m knowledge lecture-chain render-pdf -p data/raw/ppt/Lecture3-MDP.pdf`  
  随后 **scaffold** 的 `--pages-dir` 应指向该 `pages` 目录（或其中的相对路径写法 `data/processed/ppt/Lecture3-MDP/pages`）。  
- **scaffold**：只要有页图目录即可，**不依赖** alignment。  
- **vision**：需要 `ARK_API_KEY` 等（见项目 `.env`）。  
- **sync-alignment**：仅当你已有 **version 2 的 `*.alignment.json`** 时需要。  
- **llm**：需要 DeepSeek（或配置中的文本 LLM）；**必须先有每页 `slide_description`**（即先跑过 vision）。

---

## 四、路径 A：包含「人工对齐」字稿

适用：希望把语音识别/字稿按页贴到幻灯片上，再让 LLM 结合口述做清洗与讲解。

1. **准备页图**：`lecture-chain render-pdf`（见上），或 MinerU / `python -m knowledge render-pages` 等到 `_mineru_out/<stem>/pages/`。  
2. **scaffold** — 生成 enriched 壳子（默认输出 `data/processed/ppt/<stem>/<stem>.enriched.json`）：  
   `python -m knowledge lecture-chain scaffold --lecture-stem Lecture3-MDP --pages-dir data/processed/ppt/Lecture3-MDP/pages`  
3. **vision** — 填充 `slide_description`：  
   `python -m knowledge lecture-chain vision -e data/processed/ppt/Lecture3-MDP/Lecture3-MDP.enriched.json`  
4. **人工对齐** — 使用项目中的对齐界面（如 `python -m knowledge align-ui`），导出 **`data/transcripts/alignments/<name>.alignment.json`**（version 2）。  
5. **sync-alignment** — 把 alignment 里的字稿同步进 enriched：  
   `python -m knowledge lecture-chain sync-alignment -e <同上 enriched> -a <alignment.json>`  
6. **llm** — 清洗 + 教学；可按需加前序页上下文：  
   `python -m knowledge lecture-chain llm -e <enriched> --context-pages 2`  

**一键串联**（在步骤 2 已完成、且步骤 4 已产出 alignment 的前提下）：

```bash
python -m knowledge lecture-chain run-all -e <enriched> -a <alignment.json> --context-pages 2
```

`run-all` 顺序为：**vision → sync-alignment（因提供了 `-a`）→ llm**。若 enriched 里还没有 `slide_description`，请先单独跑完 vision，或不要用 `run-all` 直到 vision 完成。

---

## 五、路径 B：跳过人工对齐（无字稿）

适用：只要「看图说话」式的教学讲解，不导入逐页口述。

1. **render-pdf**（若尚无页图）→ **scaffold** → **vision**（同上）。  
2. **不要**运行 `sync-alignment`（没有 alignment 文件也可）。此时各页保持 **`transcript_status=pending`**，且 **`raw_annotation` 为空**。  
3. **llm** — 内部会把「`pending` + 空字稿」按 **无稿** 处理：主要依据 `slide_description` 写教学讲解，清洗稿为空。  

示例：

```bash
python -m knowledge lecture-chain scaffold --lecture-stem MyLecture --pages-dir data/processed/ppt/MyLecture/pages
python -m knowledge lecture-chain vision -e data/processed/ppt/MyLecture/MyLecture.enriched.json
python -m knowledge lecture-chain llm -e data/processed/ppt/MyLecture/MyLecture.enriched.json --context-pages 2
```

若仍想用 `run-all` 但**不提供** `-a`，则只会执行 **vision → llm**（不会 sync）：

```bash
python -m knowledge lecture-chain run-all -e data/processed/ppt/MyLecture/MyLecture.enriched.json --context-pages 2
```

---

## 六、可选环境变量（摘要）

| 变量 | 用途 |
|------|------|
| `ARK_API_KEY` / `ARK_BASE_URL` / `ARK_VISION_MODEL` | 视觉阶段 |
| `DEEPSEEK_API_KEY` 或 `OPENAI_API_KEY` + 配置中的 base URL | LLM 阶段（见 `knowledge.config`） |
| `TRANSCRIPT_PARTIAL_MAX_CHARS` | 对齐同步后判断 `partial` 的阈值（默认 40） |
| `LECTURE_CONTEXT_SLIDE_MAX` / `LECTURE_CONTEXT_CLEANED_MAX` | 前序页摘要里「要点 / 清洗稿」截断长度 |

---

## 七、与下游 RAG 的关系

enriched 生成后，通常再执行：

`python -m knowledge merge-enriched` → `python -m knowledge index`（或分步 `export-enriched-lecture` → `merge-corpus` → `index`）

**写入 RAG 块时**（无论经 `merge-enriched` 汇总还是分片 JSON）：每条讲义页的 **`centext` 与 `description` 只取自 `slide_description`**（不含清洗口述、教学讲解），以便索引侧重幻灯片要点；口述与讲解仍在 enriched 原文件中，Web **`enriched_lecture_read`** 等仍可读全量字段。无 `slide_description` 的页不会生成 chunk。

详见仓库根目录 [`docs/END_TO_END_GUIDE.md`](../../docs/END_TO_END_GUIDE.md) 与 [`knowledge/docs/DATA_LAYOUT.md`](../docs/DATA_LAYOUT.md)。
