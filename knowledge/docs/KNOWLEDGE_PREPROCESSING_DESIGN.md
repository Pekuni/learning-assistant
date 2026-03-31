# Knowledge 前处理与工具链设计（讨论稿）

本文档记录「课程知识库」在 **knowledge 包** 侧的统一逻辑：接收哪些输入、如何按章节组织、如何处理与建索引、如何检索，以及「问 PPT 时附带幻灯片」的路径。**实现细节以代码为准；此处为产品与架构约定。**

---

## 1. 设计目标

- **输入多样**：讲义（PDF 版 PPT）、课本 PDF、课堂材料（「PPT 页 ↔ 语音稿」）、课外资料（PDF / MD / Word / TXT 等）。
- **组织清晰**：知识库**按章节（或教学单元）**切分，便于检索过滤与教学叙事一致。
- **检索可用**：与现有 RAG（向量 + BM25 + 可选层次摘要）兼容，**输出块**可被 nanobot 的 `knowledge_query` 等工具直接消费。
- **多模态回答**：用户问讲义/PPT 内容时，回答中可附带**对应页幻灯片图片**（URL 或路径），由 Web 端渲染。

---

## 2. 输入类型与角色

| 类型 | 典型文件 | 在库中的角色 |
|------|----------|----------------|
| **讲义 PDF**（PPT 导出） | `Lecture-05-MC.pdf` | 页级或块级文本；可选每页渲染为图片作为「幻灯片锚点」。 |
| **课本 PDF** | `textbook_ch3.pdf` 或整书 | 按章节/节切块，与**同一课程章节 ID** 关联。 |
| **课堂语音稿** | `lecture05_transcript.txt`（或分段多个文件） | 口述内容块；与 **PPT 页码或页范围** 绑定（见第 4 节）。 |
| **页-稿对应关系** | 表格/YAML/JSON（人工或半自动） | 描述「第几页 ↔ 哪一段语音」或时间范围，供前处理写入元数据。 |
| **课外资料** | `.pdf` `.md` `.docx` `.txt` | 统一归为「扩展阅读」，打 `source_type=supplementary`，挂章节或 `global`。 |

**约定**：所有「属于同一讲/同一章」的材料共享同一个 **`curriculum_unit_id`**（或 `chapter_id`），便于检索后聚合与过滤。

---

## 3. knowledge「如何接收」——建议接口形态

不强制单一命令，建议**分层**：

### 3.1 目录约定（零配置起步）

```
data/
  curriculum/
    unit_l05/                    # 或 ch03_lecture05/
      slides.pdf                 # 讲义 PDF
      transcript.txt             # 本讲语音全文或分段稿
      slide_transcript_map.yaml  # 可选：页 ↔ 段落/时间范围
      extras/                    # 本讲补充材料
        reading01.pdf
        note.md
  textbook/
    book_main.pdf                # 课本（可再配 chapter_toc.yaml 说明章起止页）
  supplementary/                 # 全局课外资料（未绑定具体一讲）
    extra_paper.pdf
```

### 3.2 清单文件（推荐，便于版本管理）

- **`curriculum_manifest.yaml`（或 JSON）**：列出单元 ID、人类可读标题、讲义文件、课本章节范围、是否本讲必含资料等。
- **作用**：前处理脚本**读 manifest → 给每个块写入 `curriculum_unit_id`、`unit_title`**，避免只靠文件名猜测。

### 3.3 CLI 形态（逻辑上）

- `knowledge ingest`：扫描 `docs_dir` 或按 manifest 批量摄入。
- 未来可拆：`ingest-slides`、`ingest-textbook`、`ingest-transcript`、`link-units`（仅打标签、不重算向量）。

**原则**：**接收 = 文件系统路径 + 可选 manifest**；复杂关系不硬编码在 Python 里写死，而用数据驱动。

---

## 4. 「按章节分」与「PPT 页 ↔ 语音」——数据模型

### 4.1 章节 / 教学单元（CurriculumUnit）

- **字段示例**：`unit_id`（如 `L05`）、`chapter_ref`（如「教材第 3 章」）、`title`（如「蒙特卡洛方法」）。
- **关联**：同一 `unit_id` 下挂：讲义块、课本块、语音块、课外块。

### 4.2 幻灯片锚点（SlidePage，讲义 PDF 一页或 PPTX 一页）

- **字段示例**：`source_file`、`page_number` 或 `slide_number`、`slide_image_path`（磁盘相对路径）、`text_summary`（该页提取文本）。
- **配图**：PDF 可由「逐页光栅化」生成 PNG；PPTX 可由导出工具生成 PNG。**无图时**仍可有文本检索，但 Agent 无法用图解释。

### 4.3 语音块（TranscriptSegment）

- **字段示例**：`source_type=transcript`、`centext`、`description`、**`linked_slide_start` / `linked_slide_end`**（页码范围，可选）、或单页 `linked_slide_number`。
- **对齐策略**（由前处理实现，可多种并存）：
  - **显式表**：YAML/CSV 指定段落 ↔ 页码（最稳）。
  - **时间戳稿**：SRT → 段 ↔ 再对齐页（需额外逻辑）。
  - **关键词**：当前可用作兜底，不适合作为唯一依据。

---

## 5. 处理流程（逻辑顺序）

```mermaid
flowchart TB
  subgraph inputs [输入]
    S[讲义PDF]
    T[课本PDF]
    V[语音txt + 页映射]
    X[课外多格式]
  end
  subgraph preprocess [前处理]
    M[manifest / unit_id]
    P1[文本提取与分块]
    P2[可选逐页出图]
    P3[语音分段与挂靠页]
    P4[统一写入 structured chunks]
  end
  subgraph index [索引]
    C[Chroma + BM25 + 可选RAPTOR]
  end
  subgraph query [检索与回答]
    R[混合检索 + 章节过滤可选]
    A[nanobot tools 返回 JSON 含图片URL]
  end
  S --> P1
  T --> P1
  V --> P3
  X --> P1
  M --> P4
  P1 --> P4
  P2 --> P4
  P3 --> P4
  P4 --> C
  C --> R
  R --> A
```

1. **解析 manifest**：确定每个文件的 `curriculum_unit_id`。
2. **讲义**：PDF → 文本块（MinerU / PyPDF）；若需配图 → 逐页 PNG + 页级块。
3. **课本**：PDF → 按章/节切块（可用目录或手动 TOC）；打 `unit_id` 与 `source_type=textbook`。
4. **语音**：分段清洗 → 按映射表或规则挂到 `slide_*` / 页范围。
5. **课外**：统一转文本（Word 需先转 docx→文本或专用库）→ `source_type=supplementary`。
6. **合并**为与现有兼容的 **structured chunks 列表** → `cleaned_chunks.json` → **建索引**。

---

## 6. 检索逻辑（knowledge 工具侧）

- **默认**：与现网一致 — **混合检索**（向量 + BM25 + RRF），返回带 `chunk_id`、`content_full`、`source_type` 等。
- **扩展**：
  - **按章节过滤**：查询参数或元数据过滤 `curriculum_unit_id`（避免跨章噪声）。
  - **按来源过滤**：仅 `slides` / 仅 `textbook` / 仅 `transcript`。
- **重排**：可后续接真实 Reranker；当前占位逻辑不变。

**nanobot**：`knowledge_query` 仍吃 **自然语言 query**；章节意图可由 **LLM 从用户话里推断** 再在工具参数里传 `unit_id`（若未来工具扩展），或由 system prompt 要求先说明章节。

---

## 7. 「问 PPT 要附带 PPT」——端到端条件

要使回答里出现**可点击的幻灯片图**，需同时满足：

1. **索引块**里存在 `slide_image_path`（或等价字段），且 Web 静态服务能访问 `/assets/...`。
2. **检索结果**把该字段透出为 `slide_image_url`（相对 URL）。
3. **Agent 提示词**要求：当结果含 `slide_image_url` 时用 Markdown 图片语法输出。
4. **飞书等通道**：降级为纯文字引用页码/文件名。

**PDF 讲义**若不生成逐页图，则只能「文字答」，不能「带图」，除非后续补「PDF 逐页渲染」步骤。

---

## 8. 课外资料（多格式）

| 格式 | 处理思路 |
|------|----------|
| PDF | 与课本相同管线 |
| MD / TXT | 直接读入分块 |
| Word (.docx) | 先抽取纯文本（python-docx 等），再分块 |

统一进入同一套 **structured chunk** 与索引；**区别在 metadata**：`source_type`、`curriculum_unit_id`（或标记为全局补充）。

---

## 9. 与当前代码的关系（备忘）

- 已有：`ingest` 管线、**可选** `slide_extractor`（真 PPT）、`transcript_organizer`（语音 + 软对齐）、检索侧 `slide_image_url` 字段。
- 待对齐产品愿景：**章节 manifest**、**PDF 逐页图**、**语音-页显式映射**、**课本章与讲义单元同 ID**，均在本文档范围内分阶段落地。

---

## 10. 修订记录

- 初稿：与用户讨论「PDF 讲义 + 课本 + 语音 + 课外 + 按章节 + PPT 配图回答」的前处理与检索逻辑，**不涉及具体代码修改**。
