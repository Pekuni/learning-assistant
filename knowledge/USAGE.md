# Knowledge RAG Pipeline 操作手册

所有命令在项目根目录 `learning_assistant/` 下执行。

**端到端流程**（课本、讲义 enriched、语音对齐、向量化、Web、Agent 工具分工）见项目根目录 **[docs/END_TO_END_GUIDE.md](../docs/END_TO_END_GUIDE.md)**。

---

## 0. 前置：环境变量（.env）

在项目根目录的 `.env` 中配置以下变量（按需设置）：

| 变量 | 用途 | 默认值 | 必须 |
|------|------|--------|------|
| `OPENAI_API_KEY` 或 `DEEPSEEK_API_KEY` | LLM API Key（清洗 / 生成 / RAPTOR 摘要） | 无 | 是（清洗/生成时） |
| `OPENAI_API_BASE` 或 `OPENAI_BASE_URL` | LLM API 地址 | `https://api.deepseek.com` | 否 |
| `MODEL_NAME` | LLM 模型名 | `deepseek-chat` | 否 |
| `CLEANER_MODEL` | 清洗专用模型（不设则用 MODEL_NAME） | 同 MODEL_NAME | 否 |
| `ZHIPUAI_API_KEY` | 智谱 Embedding API Key | 无 | 是（建索引时） |
| `EMBEDDING_MODEL` | Embedding 模型名 | `embedding-3` | 否 |
| `CHUNK_SIZE` | 规则切块最大字符数（仅路径 A） | `1000` | 否 |
| `CHUNK_OVERLAP` | 规则切块重叠字符数（仅路径 A） | `200` | 否 |
| `SUB_CHUNK_MAX_CHARS` | 大块内子块最大字符数（0=不切） | `0` | 否 |
| `SUB_CHUNK_OVERLAP` | 子块重叠字符数 | `150` | 否 |
| `RAG_TOP_K` | 检索返回 Top-K | `4` | 否 |
| `KNOWLEDGE_EMBED_BATCH_SIZE` | Embedding 批大小 | `64` | 否 |

---

## 1. 阶段一：Ingest（加载 + 切分 + 清洗）

将 `.md`（或 `.pdf/.ppt`）文档加载、按标题切分、可选大模型清洗，输出结构化块。

### 路径 A：仅规则切块（不调 LLM）

```bash
python -m knowledge ingest
```

按标题 + RecursiveCharacterTextSplitter 切块，输出 `List[Document]`，不写文件。

| 参数 | 说明 |
|------|------|
| `--docs-dir <路径>` | 待摄入文档目录；默认 **`data/pdfs`**（可用环境变量 **`KNOWLEDGE_DOCS_DIR`** 或 **`PDF_DATA_DIR`** 覆盖）。课本 `*-Complete.md` 常用 **`data/processed/textbooks/complete`** |
| `--no-mineru` | 跳过 MinerU PDF 转换（只处理 .md） |
| `--index` | **已移除**：若指定则报错退出；需结构化块时请用路径 B 生成 `cleaned_chunks.json` 后再 **`python -m knowledge index`** |

### 路径 B：规则切块 + 大模型清洗（推荐）

```bash
python -m knowledge ingest --llm-clean
```

先按标题切大块，再对每块调 LLM 清洗，输出结构化 JSON。

| 参数 | 说明 |
|------|------|
| `--llm-clean` | 启用大模型清洗 |
| `--sub-chunk <N>` | 大块超过 N 字符时再切子块（默认不切）。例如 `--sub-chunk 800` |
| `--docs-dir <路径>` | 同上；默认 **`data/pdfs`** |
| `--book-id <id>` | 教科书批次 ID：按书写入 **`data/processed/corpus/textbook/split_<id>.json`** 与 **`cleaned_<id>.json`**（**不**自动合并为根目录 `cleaned_chunks.json`；需另执行 **`merge-corpus`**） |
| `--no-mineru` | 跳过 MinerU PDF 转换 |
| `--index` | **已移除**：若指定则报错退出；清洗后请先 **`merge-corpus`**（按书摄入时）再 **`python -m knowledge index`** |

**输出文件**（均在 **`data/processed/`** 下，可用 **`KNOWLEDGE_DATA_DIR`** 改数据根）：

| 文件 | 内容 |
|------|------|
| `split_chunks.json` | 未指定 `--book-id` 时：规则切块（未经 LLM） |
| `corpus/textbook/split_<book_id>.json` | 指定 `--book-id` 时：该书规则切块 |
| `cleaned_chunks.json` | 未指定 `--book-id` 时：清洗后直接写入根目录的总表 |
| `corpus/textbook/cleaned_<book_id>.json` | 指定 `--book-id` 时：该书清洗分片；多书时需 **`merge-corpus`** 合并为根目录 `cleaned_chunks.json` |

示例：

```bash
# 只切分+清洗，不建索引（先检查结果）
python -m knowledge ingest --llm-clean

# 切分+清洗+子块（大块超800字再切）
python -m knowledge ingest --llm-clean --sub-chunk 800

# 按书清洗后合并再建索引
python -m knowledge ingest --llm-clean --book-id MyBook --docs-dir data/processed/textbooks/complete
python -m knowledge merge-corpus
python -m knowledge index
```

### 合并语料与讲义导出（`merge-corpus` / `export-enriched-lecture`）

- **`python -m knowledge merge-corpus`**：读取 **`processed/corpus/textbook/cleaned_*.json`**（若无则兼容旧路径 **`textbooks/chunks`**、`by_book/`）与 **`processed/corpus/lecture/*.json`**，写出根目录 **`cleaned_chunks.json`** 并刷新缓存。  
- **`python -m knowledge export-enriched-lecture`**：扫描 enriched，将每份讲义写成 **`corpus/lecture/<enriched_id>.json`**，供 `merge-corpus` 合并。  
- **`python -m knowledge lecture-chain batch-from-raw`**：扫描 **`data/raw/ppt`** 下 PDF，对尚未生成 enriched 的条目执行 render → scaffold → vision → llm（**无字稿对齐**）；可先 **`--dry-run`**。详见 [`knowledge/lecture_chain/README.md`](lecture_chain/README.md)。  
- **`merge-cleaned-books`** 与 **`merge-enriched`**（默认）内部会转调上述流程；**`merge-enriched --legacy`** 仍直接改 `cleaned_chunks.json`（旧行为）。

---

## 2. 阶段二：Index（建索引）

从 `data/processed/cleaned_chunks.json` 读取清洗后的块，建三路索引。

```bash
python -m knowledge index
```

该命令会：
1. 读取 `data/processed/cleaned_chunks.json`
2. 构建**叶子节点**：将 centext + description 拼接做 embedding，写入 Chroma（metadata 含 type=leaf）
3. 构建 **RAPTOR 节点**：对 description 做聚类 + LLM 摘要，摘要节点也写入 Chroma（metadata 含 type=raptor_node）
4. 构建 **BM25 索引**：将 chunk_id + centext 写入 `data/processed/bm25_chunks.json`，供检索时重建 BM25

**前提**：根目录 **`data/processed/cleaned_chunks.json`** 已存在（单批 `ingest --llm-clean` 会直接生成；按书摄入则需先 **`merge-corpus`**）。

**索引写入位置**：`data/vector_db/`（Chroma 持久化目录）。

---

## 3. 阶段三：Query（检索 + 生成）

### 仅向量检索

```bash
python -m knowledge query -q "什么是贝尔曼最优方程？"
```

### 混合检索（向量 + BM25，推荐）

```bash
python -m knowledge query -q "什么是贝尔曼最优方程？" --hybrid
```

| 参数 | 说明 |
|------|------|
| `-q` / `--query` | 问题文本，默认 "什么是强化学习？" |
| `--k <数字>` | 返回 Top-K 结果，默认取 config 中 RAG_TOP_K（4） |
| `--hybrid` | 使用混合检索（向量 + BM25 + RRF 融合），否则仅向量检索 |

---

## 4. 推荐工作流

### 4.1 通用（文档放在 `data/pdfs/` 等）

```
步骤 1：放文档
  将 .md 文件放入 data/pdfs/（或设置 KNOWLEDGE_DOCS_DIR / PDF_DATA_DIR）

步骤 2：切分 + 清洗
  python -m knowledge ingest --llm-clean
  （可选加 --sub-chunk 800）

步骤 3：检查结果
  打开 data/processed/split_chunks.json   查看切块是否合理
  打开 data/processed/cleaned_chunks.json 查看清洗质量（description/artifacts 是否非空）

步骤 4：建索引（向量 + RAPTOR + BM25）
  python -m knowledge index

步骤 5：提问验证
  python -m knowledge query --hybrid -q "你的问题"
```

如果步骤 3 发现清洗结果 description 全为空，说明 LLM API 未正确连接，请检查 `.env` 中的 `OPENAI_API_KEY` 和 `OPENAI_API_BASE`。

### 4.2 课本：已从 `textbook_chain` 得到 `*-Complete.md` 之后

前置产物：`data/processed/textbooks/complete/<stem>-Complete.md`（图已内联为图注的纯 md）。

```
步骤 1：按书清洗（仅写入 corpus/textbook 分片）
  python -m knowledge ingest --llm-clean --book-id <stem> --docs-dir data/processed/textbooks/complete

步骤 2：合并为根目录 cleaned_chunks.json（多书或需与讲义合表时必做）
  python -m knowledge merge-corpus
  （`merge-cleaned-books` 与此等价，为兼容别名）

步骤 3：建索引（与 4.1 相同：Chroma 含叶子 + RAPTOR 摘要节点，另写 bm25_chunks.json）
  python -m knowledge index

步骤 4：验证
  python -m knowledge query --hybrid --corpus textbook -q "你的问题"
```

说明：**RAPTOR** 与 **BM25** 均在 **`index`** 阶段写入；`ingest --llm-clean` 本身只产出 `split_*.json` / `cleaned_*.json`（**`--book-id` 时在 `processed/corpus/textbook/`**）等，**不**写入 `vector_db/`。

---

## 5. 数据目录结构

以下路径默认以 **`data/`** 为数据根（可用环境变量 **`KNOWLEDGE_DATA_DIR`** 指向其它目录，下述相对路径整体平移）。

```
data/
  pdfs/                     # 默认文档目录（.md / .pdf）；也可用 KNOWLEDGE_DOCS_DIR 指定
  processed/
    split_chunks.json       # 规则切块（未使用 --book-id 时）
    cleaned_chunks.json     # 合并后的清洗块（供 index 读取）；由 merge-corpus 或单批无 --book-id 的 ingest 生成/更新
    bm25_chunks.json        # BM25 用倒排数据（index 后生成/更新）
    corpus/
      textbook/             # ingest --book-id：split_<id>.json、cleaned_<id>.json
      lecture/              # export-enriched-lecture / merge-enriched：每份讲义一个 JSON
  processed/textbooks/      # 课本链（textbook_chain）
    complete/               # *-Complete.md，作为 ingest --docs-dir 的输入
    _mineru_out/<stem>/     # MinerU 与 image_captions.json
    clean-result/           # 可选：sync-clean-result 复制的 cleaned JSON 副本
  processed/by_book/        # 旧版按书目录；merge-cleaned-books 仍兼容读取
  vector_db/                # Chroma 持久化（叶子向量 + RAPTOR 摘要节点）；默认路径，可用 CHROMA_DB_DIR 覆盖
  test_dataset.json         # evaluate_rag.py --generate 时可选生成
  evaluation_report.txt      # evaluate_rag.py --evaluate 默认报告路径（可 --report 改）
```

**索引产物与 RAPTOR 存放位置**：不向 `processed/` 另存一份「RAPTOR 专用文件」；RAPTOR 节点与叶子块一样写入 **`data/vector_db/`**（Chroma collection），检索结果里 `type=raptor_node` 即高层摘要节点。BM25 侧数据在 **`data/processed/bm25_chunks.json`**。

---

## 6. 常见问题

**Q: 清洗很快、description 全为空？**
A: LLM API 未连通。检查 `.env` 中 `OPENAI_API_KEY`（或 `DEEPSEEK_API_KEY`）和 `OPENAI_API_BASE`。终端会有一次警告提示失败原因。

**Q: 建索引报错找不到 cleaned_chunks.json？**
A: 先运行 `python -m knowledge ingest --llm-clean`（无 `--book-id` 时直接写出根目录总表）。若使用 **`--book-id`**，清洗后还需 **`python -m knowledge merge-corpus`** 再 `index`。

**Q: 想重新建索引？**
A: 删除 `data/vector_db/` 目录后重新运行 `python -m knowledge index`。

**Q: 想换子块大小？**
A: 重新运行 `python -m knowledge ingest --llm-clean --sub-chunk 600`（会覆盖 split_chunks.json 和 cleaned_chunks.json），然后重新 `python -m knowledge index`。

**Q: Ctrl+C 后报一长串 Traceback？**
A: 正常现象，KeyboardInterrupt 会中断当前 LLM 请求并退出，已处理的块不会丢失（但未保存到文件，需重新运行）。

---

## 7. 检索效果可视化界面

在项目根目录执行（需安装 `streamlit`，如 `pip install streamlit`）：

```bash
python -m knowledge retrieve-ui
```

或直接：

```bash
streamlit run knowledge/retrieve/retrieve_ui.py
```

浏览器会打开本地页面，可：

- **输入查询**：左侧输入问题文本
- **Top-K**：选择返回条数（1–50）
- **检索方式**：切换「仅向量」或「混合（向量 + BM25）」
- **执行检索**：显示本次检索耗时、检索方式、Top-K
- **结果列表**：每条结果展示排名、相关性得分；**混合模式**下会显示得分构成（向量 RRF / BM25 RRF 及比例）。另有 chunk_id、类型(leaf/raptor_node)、H1/H2/H3、来源文件、摘要/公式/伪代码、完整块。
- 页顶可展开 **「检索模式说明」**，含 RAPTOR 在检索中的作用说明。

---

## 8. 检索模式与 RAPTOR 说明

| 模式 | 说明 |
|------|------|
| **仅向量** | 在 Chroma 中做语义相似度检索。库内既有**叶子节点**（每段正文+摘要的向量），也有 **RAPTOR 摘要节点**（对多段 description 聚类后的高层摘要）。可能命中具体段落或章节级摘要。 |
| **混合（向量 + BM25）** | 向量检索与 BM25（仅对 centext 建索引）各取候选，用 **RRF（Reciprocal Rank Fusion）** 合并：每条最终得分 = 向量 RRF + BM25 RRF。检索 UI 中可看**得分比例**（向量占比 vs BM25 占比），便于判断是语义命中还是关键词命中。 |

**RAPTOR 在检索里的作用**：RAPTOR 节点只写入 Chroma，不参与 BM25（没有 centext）。若问题与某章节主题相近，向量检索可能先命中 RAPTOR 摘要，提供章节级上下文；叶子则提供具体段落。结果中 `type=raptor_node` 即来自 RAPTOR。

---

## 9. 检索效果评估（Hit Rate）

使用项目根目录下的 **`scripts/evaluate_rag.py`** 做检索评测：基于「问题 + 标准 chunk_id」的测试集，看 Top-K 里是否命中标准块。

### 步骤一：生成测试集

从 `data/processed/cleaned_chunks.json` 里随机抽 N 个块，用 LLM 根据每块内容生成一道依赖该块细节的题目，并记录标准答案的 `chunk_id`，写入 `data/test_dataset.json`。

```bash
# 从清洗结果中抽 10 个块，每块生成 1 道题
python scripts/evaluate_rag.py --generate 10

# 抽 20 个块，每块生成 2 道题
python scripts/evaluate_rag.py --generate 20 --per-chunk 2
```

需配置 LLM API（如 `.env` 中 `OPENAI_API_KEY`）。

### 步骤二：跑检索评测

用生成的测试集，对每题做检索，看标准 chunk_id 是否出现在 Top-K 中，统计 **Hit Rate（命中率）**，并写报告到 `data/evaluation_report.txt`。

```bash
# 仅向量检索，Top-5
python scripts/evaluate_rag.py --evaluate --k 5

# 混合检索（向量+BM25），Top-5
python scripts/evaluate_rag.py --evaluate --hybrid --k 5

# 指定报告路径
python scripts/evaluate_rag.py --evaluate --hybrid --k 5 --report data/reports/retrieve_report.txt
```

报告里每题会包含：题目、是否命中、预期 chunk_id、以及 Top-K 检索结果列表（仅向量时为 Score，混合时为 RRF/向量/BM25 分数）。

### 指标说明

| 指标 | 含义 |
|------|------|
| **Hit Rate** | 测试集中「标准答案 chunk_id 出现在 Top-K 结果中」的题目占比。越高说明检索越容易召回正确答案所在块。 |

可分别跑 `--evaluate` 与 `--evaluate --hybrid` 对比「仅向量」和「混合」的 Hit Rate，评估混合检索是否带来提升。
