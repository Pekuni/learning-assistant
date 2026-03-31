
---
name: github
description: "使用 `gh` 命令行工具（CLI）与 GitHub 交互。针对议题（issues）、拉取请求（PRs）、CI 运行和高级查询场景，分别使用 `gh issue`、`gh pr`、`gh run` 和 `gh api` 命令。"
metadata: {"nanobot":{"emoji":"🐙","requires":{"bins":["gh"]},"install":[{"id":"brew","kind":"brew","formula":"gh","bins":["gh"],"label":"安装 GitHub 命令行工具（brew）"},{"id":"apt","kind":"apt","package":"gh","bins":["gh"],"label":"安装 GitHub 命令行工具（apt）"}]}}
---

# GitHub 技能

使用 `gh` 命令行工具（CLI）与 GitHub 进行交互。若当前不在 git 目录下，需始终指定 `--repo owner/repo`（仓库所有者/仓库名）参数，或直接使用仓库 URL。

## 拉取请求（Pull Requests）

检查某个 PR 的 CI 状态：
```bash
gh pr checks 55 --repo owner/repo
```

列出最近的工作流运行记录：
```bash
gh run list --repo owner/repo --limit 10
```

查看某次运行记录并定位失败步骤：
```bash
gh run view <run-id> --repo owner/repo
```

仅查看失败步骤的日志：
```bash
gh run view <run-id> --repo owner/repo --log-failed
```

## 用于高级查询的 API

`gh api` 命令适用于获取其他子命令无法访问的数据。

获取指定字段的 PR 信息：
```bash
gh api repos/owner/repo/pulls/55 --jq '.title, .state, .user.login'
```

## JSON 输出

大多数命令支持通过 `--json` 参数输出结构化数据，可搭配 `--jq` 参数进行数据过滤：

```bash
gh issue list --repo owner/repo --json number,title --jq '.[] | "\(.number): \(.title)"'
```
