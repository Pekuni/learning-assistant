---
name: academic-router
description: 学术/领域问答路由与检索策略，默认优先本地知识库；讲义模式下让位于 lecture-enriched。
always: true
---

# Academic Router

本技能负责协调 `knowledge_query`、`web_search`、`web_fetch` 的使用顺序。

## 前置例外：讲义模式优先

如果系统已经提供 `lecture_enriched_id`，或者当前上下文可使用 `enriched_lecture_read`，则说明你处于讲义模式。

这时必须先遵循 `lecture-enriched` 的规则：

- 先读当前页
- 再读邻页
- 再读整讲或指定范围
- 只有讲义内容不足时，才进入 `knowledge_query`
- 只有讲义和知识库都不足时，才进入 `web_search` / `web_fetch`

讲义模式下，不允许把“强化学习问题必须先 knowledge_query”当作第一步。

## 非讲义模式的 RL 规则

如果不是讲义模式，且问题明显属于强化学习（如 Bellman 方程、MDP、DP、TD、MC、Q-learning、策略梯度、价值函数等），则：

1. 必须先调用一次 `knowledge_query`
2. 默认使用 `mode="hybrid"`
3. 若首次结果为空或明显跑偏，再改写 query 重试
4. 只有本地知识库仍不足时，才允许 `web_search`
5. 若网络搜索 snippet 不足，再使用 `web_fetch`

## 编号型引用的校验规则

对 `练习X.Y / 例X.Y / 定理X.Y / 公式(X.Y) / 图X.Y / 算法X.Y` 这类问题，不能把“相近编号”当成命中。

你必须检查结果里是否真的出现了对应编号，重点看：

- `description`
- `H1 / H2 / H3`
- `source_file`
- `content_full`

如果用户问的是 `练习4.9`，而结果只有 `练习4.8` 或 `练习4.10`，这不算命中。

## 查询改写原则

普通概念问答：

- 优先保留学科核心术语
- 中英混写时可补一轮英文

编号型问答：

- 优先使用短而精确的编号 query
- 例如先用 `练习4.9`、`Exercise 4.9`
- 不要一开始就加一大串泛化词，如“强化学习 Sutton Barto 动态规划”，否则容易把编号稀释掉

## 联网兜底

只有当本地讲义与知识库都不能回答，或者用户明确要求课外/最新资料时，才允许联网。

回答时要明确区分来源：

- 本地知识库
- 网络搜索结果

如果两边都没有可靠证据，就明确说明未找到，不要猜。 
