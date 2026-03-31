# Structured chunk v1（`cleaned_chunks.json` 单条）

与 `data/processed/cleaned_chunks.json` 中每条记录对齐，供 ingest / 索引 / 检索共用。

## 顶层字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `H1`, `H2`, `H3` | string | 标题层级（课本来自 Markdown；讲义可用课程名 + 页） |
| `centext` | string | 正文（检索与回答的主语义） |
| `description` | string | LLM 摘要（嵌入与 RAPTOR 聚类） |
| `artifacts` | object | `pseudocode`, `major_equation` |
| `source_file` | string | 来源文件名或逻辑名 |
| `block_id` | string | 可选，规则切块块 id |
| `sub_index`, `sub_total` | int | 可选，子块序号 |
| `metadata` | object | 见下 |

## `metadata` 必填与推荐

| 字段 | 说明 |
|------|------|
| `chunk_id` | UUID，全库唯一 |
| `corpus` | `textbook` \| `lecture_slide` \| `assignment` \| `notice` \| `paper` \| `code` |
| `slide_image_path` | 可选，相对仓库根的路径，用于回答中 `slide_image_url` |
| `slide_number` | 可选，幻灯片页码（1-based） |
| `lecture_stem`, `page_idx`, `enriched_id` | 可选，讲义溯源 |
| `material_kind`, `course_id`, … | 可选，与教师材料任务兼容 |

## 嵌入文本

向量嵌入使用 `knowledge.schema.chunk_v1.chunk_to_embedding_text`：**不包含**路径、id；包含轻量 `H2/H3`、`description`、`centext`。
