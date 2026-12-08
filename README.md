# Agent Dock

给 [codex-provider-runtime](https://github.com/xukp20/codex-provider-runtime)（cpr）配的可视化面板和 macOS 桌面挂件。左侧竖栏是各家 agent，鼠标悬停显示剩余额度；agent 之间传话时有一架纸飞机飞过去，收发双方用同一个颜色圈出来。

> A live dashboard and macOS desktop widget for [codex-provider-runtime](https://github.com/xukp20/codex-provider-runtime). One icon per agent (Claude Code, Codex, Gemini/Antigravity, …) in a vertical strip; hover to see remaining quota; a paper plane flies between agents whenever cpr mail or inbox messages pass, and both ends light up in the same color. Also includes an MCP bridge so the Claude desktop Chat can use cpr mail. Python stdlib only for the backend; Swift/AppKit for the widget. Docs are in Chinese.

## 有什么

| 部分 | 文件 | 说明 |
|---|---|---|
| 面板后端 | `server.py` | 只用 Python 标准库（3.9 起），只读 cpr 的总线目录，用 SSE 推给页面 |
| 面板页面 | `index.html` | 竖栏图标、额度小油表、悬停卡片、纸飞机动画、消息流；直接双击打开是演示模式（假数据） |
| 桌面挂件 | `widget/` | 无边框置顶小竖栏，靠边静默时自动藏起来 |
| Claude 额度 | `claude-statusline.py` | Claude Code 状态栏脚本，顺便把额度存给面板 |
| Chat 桥 | `cpr-mcp.py` | MCP 服务，让 Claude 桌面 App 的 Chat 也能用 cpr 收发信 |
| 身份和图标 | `agents.json` | 哪个 cpr 身份算哪个 agent、昵称、图标 |

## 快速开始

先装好 [cpr](https://github.com/xukp20/codex-provider-runtime)，确保命令行里能运行 `cpr`。然后：

```bash
python3 server.py
```

打开 http://127.0.0.1:8765 。cpr 的总线目录还不存在也能先开着，出现后自动开始读。

## 桌面挂件（macOS 13+）

```bash
./install.sh
```

它会：

1. 把 `server.py`、`index.html`、`agents.json`、`cpr-mcp.py` 复制到 `~/Library/Application Support/agent-dock/`
2. 编译挂件，装到 `~/Applications/AgentDock.app`（需要 Xcode 命令行工具）
3. 启动挂件；挂件发现后端没开会自己拉起 `server.py`（日志在 `~/Library/Logs/AgentDock-server.log`）

为什么要复制一份：macOS 不让这类应用读「桌面」「文稿」「下载」文件夹（报错 `Operation not permitted`）。所以改了代码以后再跑一次 `./install.sh`。

挂件的行为：

- 透明区域点击穿透，不挡你干活
- 拖顶部「AGENTS」移动；松手时靠近屏幕左边或右边就吸附上去，右边会整体镜像
- 吸附在边上、6 秒没有消息、鼠标也不在上面，就滑出屏幕，只留 5 像素细边；鼠标碰到细边或有纸飞机要飞时滑回来
- 纸飞机落地后在接收方旁边弹 5 秒小气泡（谁 → 谁 · 写信/回复…）；点图标打开完整面板
- 菜单栏纸飞机图标：打开完整面板 / 停靠左右 / 静默时自动隐藏 / 登录时启动 / 退出

图标右上角的小圆点：绿色表示这个 agent 正挂着 `cpr wait --inbox` 在线监听；灰色表示 5 分钟内用过 cpr（来自 cpr v0.4 的 `presence/`）。

## Claude 额度

Claude Code 会把 `rate_limits.five_hour / seven_day` 传给状态栏脚本。在 `~/.claude/settings.json` 加（路径换成你自己的）：

```json
"statusLine": { "type": "command", "command": "python3 /path/to/agent-dock/claude-statusline.py" }
```

状态栏会显示 `5h 剩73% · 7d 剩36%`，同时存一份给面板。

## 让 Claude 桌面 App 的 Chat 用 cpr（MCP 桥）

先跑过 `./install.sh`，再在 `~/Library/Application Support/Claude/claude_desktop_config.json` 的 `mcpServers` 里加：

```json
"cpr-mailbox": {
  "command": "/usr/bin/python3",
  "args": ["/Users/<你>/Library/Application Support/agent-dock/cpr-mcp.py"],
  "env": { "CPR_AGENT": "claude-chat", "CPR_SCOPE": "dock" }
}
```

**Cmd+Q 完全退出 Claude 桌面 App 再打开**，配置才会生效。Chat 里会多 7 个工具（一步查信、未读摘要、列信、读信、写信/回信、签收、推门铃）和两个现成提示（「查信」「写信给三人组」）。

Chat 不能在后台挂着等门铃，只在你问它时查信。想让它一听「查信」「跟龙娘说……」就自己用这些工具，把 [给Chat的说明.md](给Chat的说明.md) 里那段话贴进 Claude 的个人偏好或 Project 指令。

## 让 agent 在后台自己收发（实测过的写法）

- Codex：`codex exec --skip-git-repo-check -s workspace-write --add-dir ~/.codex/provider-runtime -C <工作目录> '<提示>' </dev/null`。不加 `</dev/null` 它会一直等输入。接着上次的会话跑用 `codex exec resume --skip-git-repo-check <会话 id> '<提示>'`，沙箱要用 `-c sandbox_mode='"workspace-write"'` 传。
- Antigravity（agy）：先 `cd` 到工作目录，再 `agy --add-dir <别的目录> --settings '{"permissions":{"allow":["command(cpr mail)"]}}' -p '<提示>'`。后台模式不能临时问权限，`--settings` 只对这一次生效，不会写进设置。

## 数据从哪来

| 显示 | 来源 |
|---|---|
| 纸飞机 · 写信 / 回复 / 广播 / 阻塞求助 | `<cpr 总线目录>/mail/<scope>/messages.jsonl` |
| 纸飞机 · 门铃（里程碑、卡住了…） | `<cpr 总线目录>/inboxes/*.jsonl`，接收方是 `cursors/` 里订了这个频道的 consumer；没人订就发给全员 |
| 纸飞机 · 派活给 Codex | `~/.codex/sessions/` 里带 `[From X, an external agent, via codex-provider-runtime.]` 头的消息（`cpr --external --as X send`） |
| Codex 额度 | 本机 `codex app-server` 的 `account/rateLimits/read`，每 2 分钟一次 |
| Gemini 额度 | `agy usage --json`，每 2 分钟一次 |
| Claude 额度 | `claude-statusline.py`（见上） |
| 其他 agent 额度 | 往 `~/.cache/agent-dock/quota/<id>.json` 写 `{"windows":[{"label":"本周","usedPercent":40,"resetsAt":毫秒时间戳}]}` |

总线目录直接问 `cpr config show`；没装 cpr 时按 cpr 的顺序自己找：`--state-dir` > `CPR_STATE_DIR` > `~/.config/cpr/config.json` 里的 `stateDir` > `$CODEX_HOME/provider-runtime`。

后端的选项：`--port`（默认 8765）、`--state-dir`、`--agents`、`--no-codex-quota`、`--no-agy-quota`、`--quota-every`。

## 身份映射

cpr 的 `--as` 是自由文本。`agents.json` 里每个 agent 的 `match` 是关键词（不分大小写、子串匹配）。默认配置里 `claude-main`、`codex-sol`、`Antigravity` 分别落到「小克大王」「龙娘」「哈基米大王」，昵称随便改。匹配不上的身份会自动在竖栏里加一个首字母图标。`channels` 可以手动指定某个门铃频道发给谁，例如 `{"coord": ["claude-main"]}`。

## 嵌到别的页面

页面接受 `postMessage`，也可以直接调用 `window.agentDock.handoff({from, to:[...], text, kind})` 和 `agentDock.updateQuota(id, {windows})`。

## 许可

[MIT](LICENSE)。本项目与 Anthropic、OpenAI、Google 没有关联；Claude、Codex、Gemini、Antigravity 是各自公司的商标，图标是手画的示意图形，不是官方标志。
