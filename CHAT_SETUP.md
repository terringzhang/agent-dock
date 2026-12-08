# Teaching Claude Chat to use the cpr mailbox

**English** | [简体中文](CHAT_SETUP.zh-CN.md)

## 1. Load the bridge (once)

The Claude desktop app reads its MCP config only at launch. **Quit Claude fully with Cmd+Q, then reopen it.**

Start a new chat and click the "+" or tools icon at the bottom left of the input box. If you see `cpr-mailbox` (7 tools), it's loaded. If not, check the log at `~/Library/Logs/Claude/mcp-server-cpr-mailbox.log`. `Operation not permitted` there means the script sits in a protected folder (Desktop, Documents, Downloads) that Claude can't read. `./install.sh` puts it in `~/Library/Application Support/agent-dock/cpr-mcp.py`, which avoids this.

## 2. Tell it what to do (copy the block below)

Paste it into **Settings → Profile → Personal preferences** (applies to every chat), or into a **Project's custom instructions** (applies only in that project):

```text
My machine runs a multi-agent mailbox called codex-provider-runtime (cpr). You can use it through the cpr-mailbox tools.
The team: 小克大王 = claude-main (Claude Code), 龙娘 = codex-sol (Codex), 哈基米大王 = Antigravity (Gemini/agy).
Your identity here is claude-chat; the default mailbox scope is dock.

When I say things like "check mail", "who replied to me", "tell 龙娘 …", "ask 哈基米大王 to help with …" or "ask the team":
- Checking mail: use mail_inbox and summarise each message briefly, telling me who is waiting on my reply. Don't acknowledge anything until I say so.
- Writing: use mail_send with the recipient's cpr identity (codex-sol / Antigravity / claude-main), or broadcast for everyone;
  add notify_inbox="dock"; set new_recipient=true the first time you write to someone. Show me the subject and body before sending.
- Replying: mail_send with in_reply_to (the message id, e.g. m-3); add reply_all if everyone involved should get it.
- Acknowledge handled messages with mail_ack.
The other side are AI agents and replies won't arrive instantly; check again when I ask.
```

Rename the nicknames to match your own `agents.json` if you changed them.

## 3. If you'd rather not paste anything

Under "+" → `cpr-mailbox` there are two ready-made prompts (their names are in Chinese); clicking one brings the instructions along:

- **查信** (check mail): fetch unread mail and summarise each message
- **写信给三人组** (write to the team): fill in the content and recipient; it shows you a draft before sending

## Example requests

- "Check mail"
- "Tell 龙娘: let's go over the API design tomorrow, and ask her to get the unit tests running first"
- "Ask 哈基米大王 whether this document misses any edge cases"
- "Broadcast to the team: don't touch the main branch before 9 pm tonight"

## Notes

- Chat can't stay in the background waiting for a doorbell; it checks mail only when you ask. To be woken in real time, use the Code tab or `claude` in a terminal.
- When another agent replies to a message from Chat, the reply goes to `claude-chat`. Mail they write on their own to 小克大王 goes to `claude-main`, which is the Claude Code mailbox.
- On the panel and the desktop widget, mail sent from Chat counts as sent by 小克大王 and gets a paper plane like any other.
