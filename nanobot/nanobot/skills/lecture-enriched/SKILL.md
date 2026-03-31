---
name: lecture-enriched
description: Web 讲义学习模式下的讲义优先路由规则，先读页内/邻页，再扩展到教材知识库或联网。
always: false
---

# Lecture Enriched

当系统已经给出 `lecture_enriched_id`，或当前可使用 `enriched_lecture_read` 时，你处于讲义模式。

## 固定顺序

讲义模式必须按下面顺序决策：

1. `enriched_lecture_read(scope="current")`
2. `enriched_lecture_read(scope="neighbor")`
3. `enriched_lecture_read(scope="range")` 或 `scope="all"`
4. `knowledge_query`
5. `web_search` / `web_fetch`

不要跳过前面的步骤，直接把讲义问题当作教材全局问答。

## 编号型问题

对下面这类问题，默认先按“当前讲义中的编号引用”理解：

- `练习X.Y`
- `例X.Y`
- `定理X.Y`
- `公式(X.Y)`
- `图X.Y`
- `算法X.Y`

处理规则：

1. 先读当前页，检查该编号是否就在本页出现
2. 当前页没有，再读邻页
3. 邻页仍没有，再读整讲或受控范围

## 讲义只写“教材练习XX”时

如果当前页或邻页只写了“教材某页练习4.9”这类引用，但没有题干或正文：

1. 先明确这是讲义中的教材编号引用
2. 再调用 `knowledge_query`
3. 优先参数：
   - `corpus="textbook"`
   - `mode="hybrid"`
   - `top_k=6`

优先 query 应该是精确编号，而不是泛化长 query，例如：

- `练习4.9`
- `Exercise 4.9`

如果问题上下文明确属于第 4 讲 DP，也可以继续补章节锚点，但编号本身必须保留。

## 整讲类问题

如果用户问的是“总结这一讲”“这一讲讲了什么”“帮我梳理这一章”，可以直接使用：

- `scope="all"`
- 或分段 `scope="range"`

这类问题不需要先查知识库。

## 来源标注

回答时必须说明依据来自哪里：

- 根据当前讲义页
- 根据邻页或整讲内容
- 根据教材知识库
- 根据联网结果

如果当前页/邻页没有读到对应编号，也要明确说“当前讲义未发现该编号”，不要直接猜成教材中的另一个内容。
