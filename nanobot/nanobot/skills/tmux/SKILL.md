---
name: tmux
description: 通过发送按键指令和抓取面板输出，远程控制 tmux 会话以实现交互式命令行操作。
metadata: {"nanobot":{"emoji":"🧵","os":["darwin","linux"],"requires":{"bins":["tmux"]}}}
---

# tmux 技能

仅在需要**交互式 TTY** 时使用 tmux。对于长时间运行的非交互式任务，优先使用 exec 后台模式。

## 快速入门（独立套接字 + exec 工具）

```bash
SOCKET_DIR="${NANOBOT_TMUX_SOCKET_DIR:-${TMPDIR:-/tmp}/nanobot-tmux-sockets}"
mkdir -p "$SOCKET_DIR"
SOCKET="$SOCKET_DIR/nanobot.sock"
SESSION=nanobot-python

tmux -S "$SOCKET" new -d -s "$SESSION" -n shell
tmux -S "$SOCKET" send-keys -t "$SESSION":0.0 -- 'PYTHON_BASIC_REPL=1 python3 -q' Enter
tmux -S "$SOCKET" capture-pane -p -J -t "$SESSION":0.0 -S -200
```

启动会话后，务必打印监控命令：

```
监控方式：
  tmux -S "$SOCKET" attach -t "$SESSION"
  tmux -S "$SOCKET" capture-pane -p -J -t "$SESSION":0.0 -S -200
```

## 套接字命名规范

- 使用 `NANOBOT_TMUX_SOCKET_DIR` 环境变量指定套接字目录
- 默认套接字路径：`"$NANOBOT_TMUX_SOCKET_DIR/nanobot.sock"`

## 面板定位与命名规则

- 目标格式：`session:window.pane`（默认值为 `:0.0`）
- 名称保持简短，避免包含空格
- 查看会话/面板：`tmux -S "$SOCKET" list-sessions`、`tmux -S "$SOCKET" list-panes -a`

## 查找会话

- 列出指定套接字的所有会话：`{baseDir}/scripts/find-sessions.sh -S "$SOCKET"`
- 扫描所有套接字：`{baseDir}/scripts/find-sessions.sh --all`（使用 `NANOBOT_TMUX_SOCKET_DIR` 环境变量）

## 安全发送输入指令

- 优先使用字面量发送：`tmux -S "$SOCKET" send-keys -t target -l -- "$cmd"`
- 发送控制键：`tmux -S "$SOCKET" send-keys -t target C-c`（示例：发送 Ctrl+C）

## 监控输出内容

- 抓取近期历史输出：`tmux -S "$SOCKET" capture-pane -p -J -t target -S -200`
- 等待指定提示符出现：`{baseDir}/scripts/wait-for-text.sh -t session:0.0 -p 'pattern'`
- 允许附加会话；退出附加使用 `Ctrl+b d`

## 启动进程

- 运行 Python 交互式解释器（REPL）时，需设置 `PYTHON_BASIC_REPL=1`（非基础版 REPL 会破坏按键发送流程）

## 系统兼容（Windows / WSL）

- tmux 原生支持 macOS/Linux；Windows 系统需使用 WSL 并在 WSL 内安装 tmux
- 本技能仅开放给 `darwin`/`linux` 系统，且要求 `tmux` 已加入系统 PATH

## 编排代码智能体（Codex、Claude Code）

tmux 擅长并行运行多个代码智能体：

```bash
SOCKET="${TMPDIR:-/tmp}/codex-army.sock"

# 创建多个会话
for i in 1 2 3 4 5; do
  tmux -S "$SOCKET" new-session -d -s "agent-$i"
done

# 在不同工作目录启动智能体
tmux -S "$SOCKET" send-keys -t agent-1 "cd /tmp/project1 && codex --yolo 'Fix bug X'" Enter
tmux -S "$SOCKET" send-keys -t agent-2 "cd /tmp/project2 && codex --yolo 'Fix bug Y'" Enter

# 轮询完成状态（检查提示符是否返回）
for sess in agent-1 agent-2; do
  if tmux -S "$SOCKET" capture-pane -p -t "$sess" -S -3 | grep -q "❯"; then
    echo "$sess: 完成"
  else
    echo "$sess: 运行中..."
  fi
done

# 获取已完成会话的完整输出
tmux -S "$SOCKET" capture-pane -p -t agent-1 -S -500
```

**实用技巧：**
- 为并行修复任务使用独立的 git worktree（避免分支冲突）
- 在全新克隆的代码库中，先执行 `pnpm install` 再运行 codex
- 通过检测 shell 提示符（`❯` 或 `$`）判断任务完成状态
- Codex 执行非交互式修复时，需添加 `--yolo` 或 `--full-auto` 参数

## 清理会话

- 终止单个会话：`tmux -S "$SOCKET" kill-session -t "$SESSION"`
- 终止指定套接字的所有会话：`tmux -S "$SOCKET" list-sessions -F '#{session_name}' | xargs -r -n1 tmux -S "$SOCKET" kill-session -t`
- 清空私有套接字的所有内容：`tmux -S "$SOCKET" kill-server`

## 辅助工具：wait-for-text.sh

`{baseDir}/scripts/wait-for-text.sh` 用于轮询面板输出，检测是否出现指定正则表达式（或固定字符串），支持超时设置：

```bash
{baseDir}/scripts/wait-for-text.sh -t session:0.0 -p 'pattern' [-F] [-T 20] [-i 0.5] [-l 2000]
```

参数说明：
- `-t`/`--target`：面板目标（必填）
- `-p`/`--pattern`：匹配的正则表达式（必填）；添加 `-F` 表示匹配固定字符串
- `-T`：超时秒数（整数，默认 15）
- `-i`：轮询间隔秒数（默认 0.5）
- `-l`：搜索的历史行数（整数，默认 1000）
