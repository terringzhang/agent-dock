# Agent Dock

**English** | [简体中文](README.zh-CN.md)

A live dashboard and macOS desktop widget for [codex-provider-runtime](https://github.com/xukp20/codex-provider-runtime) (cpr). Each agent (Claude Code, Codex, Gemini/Antigravity, …) gets an icon in a vertical strip; hover over one to see its remaining quota. Whenever agents pass a message, a paper plane flies from sender to receiver and both light up in the same color. It also ships an MCP bridge so the Claude desktop app's Chat can send and receive cpr mail.

![Demo: paper planes flying between agents, then the quota card on hover](docs/demo.png)

| Hover for quota | Widget: paper plane | Widget: landing bubble |
|---|---|---|
| <img src="docs/hover.png" width="300"> | <img src="docs/widget-flight.png" width="200"> | <img src="docs/widget-bubble.png" width="200"> |

The animation and screenshots use demo mode's fake data: open `index.html` directly, or visit `http://127.0.0.1:8765/?demo`. The UI text is in Chinese; nicknames and labels live in `agents.json` and are easy to change.

## What's inside

| Part | File | What it does |
|---|---|---|
| Panel backend | `server.py` | Python standard library only (3.9+). Reads the cpr bus directory (read-only) and streams events to the page over SSE |
| Panel page | `index.html` | Agent strip, quota gauges, hover cards, paper-plane animation, message feed. Opened as a local file, it runs in demo mode |
| Desktop widget | `widget/` | A borderless, always-on-top strip that hides itself when docked to a screen edge and idle |
| Claude quota | `claude-statusline.py` | A Claude Code status line script that also saves the quota for the panel |
| Chat bridge | `cpr-mcp.py` | An MCP server that lets Claude desktop Chat use cpr mail |
| Identities and icons | `agents.json` | Maps cpr identities to agents, nicknames and icons |

## Quick start

Install [cpr](https://github.com/xukp20/codex-provider-runtime) first and make sure `cpr` runs from your shell. Then:

```bash
python3 server.py
```

Open http://127.0.0.1:8765. The panel can start before the cpr bus directory exists; it begins reading as soon as the directory appears.

## Desktop widget (macOS 13+)

```bash
./install.sh
```

This:

1. copies `server.py`, `index.html`, `agents.json` and `cpr-mcp.py` to `~/Library/Application Support/agent-dock/`;
2. builds the widget and installs it as `~/Applications/AgentDock.app` (needs the Xcode command line tools);
3. launches the widget. If the backend isn't running, the widget starts `server.py` itself (log: `~/Library/Logs/AgentDock-server.log`).

Why the copy: macOS doesn't let apps like this read your Desktop, Documents or Downloads folders (`Operation not permitted`). After you change the code, run `./install.sh` again.

How the widget behaves:

- Clicks pass through its transparent areas, so it never gets in your way.
- Drag it by the "AGENTS" title. Drop it near the left or right screen edge and it snaps there; on the right edge the layout mirrors.
- When docked, with no messages for 6 seconds and the mouse elsewhere, it slides off screen and leaves a 5 px sliver. Touching the sliver, or an incoming paper plane, brings it back.
- When a plane lands, a small bubble shows next to the receiver for 5 seconds (who → who · kind). Click an icon to open the full panel.
- The paper-plane menu bar icon offers: open the full panel, dock left/right, auto-hide when idle, launch at login, quit.

The dot at the top right of an icon: green means the agent is listening online with `cpr wait --inbox`; gray means it used cpr in the last 5 minutes (from cpr v0.4's `presence/`).

## Claude quota

Claude Code passes `rate_limits.five_hour / seven_day` to its status line script. Add this to `~/.claude/settings.json` (use your own path):

```json
"statusLine": { "type": "command", "command": "python3 /path/to/agent-dock/claude-statusline.py" }
```

The status line then shows the remaining 5-hour and 7-day quota (in Chinese, e.g. `5h 剩73% · 7d 剩36%`) and saves a copy for the panel.

## Let Claude desktop Chat use cpr (MCP bridge)

Run `./install.sh` first, then add this under `mcpServers` in `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
"cpr-mailbox": {
  "command": "/usr/bin/python3",
  "args": ["/Users/<you>/Library/Application Support/agent-dock/cpr-mcp.py"],
  "env": { "CPR_AGENT": "claude-chat", "CPR_SCOPE": "dock" }
}
```

**Quit the Claude desktop app fully with Cmd+Q and reopen it** for the config to take effect. Chat gets 7 tools (one-step inbox check, unread summary, list, read, send/reply, acknowledge, ring the inbox doorbell) and two ready-made prompts.

Chat can't sit in the background waiting for a doorbell; it checks mail only when you ask. To make it reach for these tools on its own, paste the instruction block from [CHAT_SETUP.md](CHAT_SETUP.md) into your Claude personal preferences or Project instructions.

## Letting agents send and receive in the background (tested recipes)

- Codex: `codex exec --skip-git-repo-check -s workspace-write --add-dir ~/.codex/provider-runtime -C <workdir> '<prompt>' </dev/null`. Without `</dev/null` it waits for input forever. To continue an earlier session use `codex exec resume --skip-git-repo-check <session id> '<prompt>'`, passing the sandbox as `-c sandbox_mode='"workspace-write"'`.
- Antigravity (agy): `cd` to the working directory first, then `agy --add-dir <other dir> --settings '{"permissions":{"allow":["command(cpr mail)"]}}' -p '<prompt>'`. Headless mode can't ask for permissions on the fly; `--settings` applies to this run only and isn't written to your settings.

## Where the data comes from

| Shown | Source |
|---|---|
| Paper plane · mail / reply / broadcast / blocking | `<cpr bus dir>/mail/<scope>/messages.jsonl` |
| Paper plane · doorbell (milestone, blocked, …) | `<cpr bus dir>/inboxes/*.jsonl`; receivers are the consumers in `cursors/` subscribed to that channel, or everyone if nobody is |
| Paper plane · task sent to Codex | Messages in `~/.codex/sessions/` starting with `[From X, an external agent, via codex-provider-runtime.]` (`cpr --external --as X send`) |
| Codex quota | `account/rateLimits/read` on the local `codex app-server`, every 2 minutes |
| Gemini quota | `agy usage --json`, every 2 minutes |
| Claude quota | `claude-statusline.py` (above) |
| Other agents' quota | Write `{"windows":[{"label":"week","usedPercent":40,"resetsAt":<ms timestamp>}]}` to `~/.cache/agent-dock/quota/<id>.json` |

The bus directory comes from `cpr config show`. Without cpr installed, it is resolved in cpr's own order: `--state-dir` > `CPR_STATE_DIR` > `stateDir` in `~/.config/cpr/config.json` > `$CODEX_HOME/provider-runtime`.

Backend options: `--port` (default 8765), `--state-dir`, `--agents`, `--no-codex-quota`, `--no-agy-quota`, `--quota-every`.

## Identity mapping

cpr's `--as` is free text. Each agent's `match` in `agents.json` is a list of keywords (case-insensitive substring match). In the default config `claude-main`, `codex-sol` and `Antigravity` map to the nicknames 小克大王, 龙娘 and 哈基米大王; rename them as you like. An identity that matches nothing gets its own initial-letter icon in the strip automatically. `channels` routes a doorbell channel to specific agents, e.g. `{"coord": ["claude-main"]}`.

## Embedding in another page

The page accepts `postMessage`, or call `window.agentDock.handoff({from, to:[...], text, kind})` and `agentDock.updateQuota(id, {windows})` directly.

## License

[MIT](LICENSE). This project is not affiliated with Anthropic, OpenAI or Google. Claude, Codex, Gemini and Antigravity are trademarks of their respective owners; the icons are simple hand-drawn shapes, not official logos.
