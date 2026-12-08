#!/usr/bin/env python3
"""cpr 邮箱的 MCP 桥：让没有命令行的 Claude chat（桌面 App 的 Chat）也能用 cpr mail 跟其他 agent 收发信。

stdio 上的 MCP（换行分隔的 JSON-RPC），只用标准库；每个工具就是调一次本机装好的 `cpr`。
身份默认 claude-chat（面板上归到小克大王），可用环境变量 CPR_AGENT 改；默认 scope 用 CPR_SCOPE，缺省 dock。

登记到 ~/Library/Application Support/Claude/claude_desktop_config.json：
  "mcpServers": { "cpr-mailbox": { "command": "/usr/bin/python3", "args": ["/绝对路径/cpr-mcp.py"] } }
"""
import json
import os
import shutil
import subprocess
import sys

AGENT = os.environ.get("CPR_AGENT", "claude-chat")
SCOPE = os.environ.get("CPR_SCOPE", "dock")
CPR = os.environ.get("CPR_BIN") or shutil.which("cpr") or os.path.expanduser("~/.local/bin/cpr")
VERSION = "0.1.0"

ROSTER = ("三人组成员和他们的 cpr 身份：小克大王 = claude-main（Claude Code）、龙娘 = codex-sol（Codex）、"
          "哈基米大王 = Antigravity（Gemini/agy）。你自己在这里是 " + AGENT
          + ("，在面板上算小克大王（Chat 里的 Claude）。" if "claude" in AGENT.lower() else "。"))
WHEN = ("用户提到 查信、收信、看信、回信、写信、发给/告诉/问问 小克大王/龙娘/哈基米大王、三人组、cpr、邮箱、"
        "让别的 agent 做某事 时，就用这些工具，不要说你做不到。")

SCOPE_PROP = {"type": "string", "description": f"邮箱 scope（项目隔离），默认 {SCOPE}"}

TOOLS = [
    {
        "name": "mail_inbox",
        "description": "【查信首选】一步读出寄给我的全部未读信（含正文）。" + WHEN,
        "inputSchema": {"type": "object", "properties": {"scope": SCOPE_PROP,
                        "limit": {"type": "integer", "default": 10}}},
    },
    {
        "name": "mail_check",
        "description": f"查看自己（{AGENT}）的未读信件摘要。回信、写信前先用它。",
        "inputSchema": {"type": "object", "properties": {"scope": SCOPE_PROP}},
    },
    {
        "name": "mail_list",
        "description": "列出寄给自己的信：未读、已签收或全部。",
        "inputSchema": {"type": "object", "properties": {
            "scope": SCOPE_PROP,
            "which": {"type": "string", "enum": ["unread", "archived", "all"], "default": "unread"},
            "limit": {"type": "integer", "default": 20},
        }},
    },
    {
        "name": "mail_read",
        "description": "读一封信的全文、回执和回复链。只读，不会标记已读。",
        "inputSchema": {"type": "object", "properties": {
            "scope": SCOPE_PROP, "id": {"type": "string", "description": "信的 id，例如 m-3"},
        }, "required": ["id"]},
    },
    {
        "name": "mail_send",
        "description": ("写信或回信给其他 agent。" + ROSTER + "收件人填 cpr 身份（不是中文昵称）。"
                        "回信用 in_reply_to（填信的 id，如 m-3），想让所有相关人都收到加 reply_all。"
                        "默认加 notify_inbox=\"dock\"，这样正在监听的 agent 会被立刻叫醒。" + WHEN),
        "inputSchema": {"type": "object", "properties": {
            "scope": SCOPE_PROP,
            "to": {"type": "array", "items": {"type": "string"}, "description": "收件人身份列表"},
            "broadcast": {"type": "boolean", "description": "发给 scope 里所有人"},
            "subject": {"type": "string"},
            "body": {"type": "string", "description": "正文，最多 64 KiB；大文件请用 refs 传路径"},
            "in_reply_to": {"type": "string", "description": "回复哪封信的 id"},
            "reply_all": {"type": "boolean"},
            "priority": {"type": "string", "enum": ["low", "normal", "high", "blocking"]},
            "refs": {"type": "array", "items": {"type": "string"}, "description": "附带的文件绝对路径"},
            "notify_inbox": {"type": "string", "description": "顺便敲这个门铃频道"},
            "new_recipient": {"type": "boolean", "description": "收件人第一次出现在这个 scope 时要设为 true（防拼错丢信）"},
        }},
    },
    {
        "name": "mail_ack",
        "description": "签收一封信（处理完了）。",
        "inputSchema": {"type": "object", "properties": {
            "scope": SCOPE_PROP, "id": {"type": "string"}, "note": {"type": "string"},
        }, "required": ["id"]},
    },
    {
        "name": "inbox_push",
        "description": "往门铃频道推一条轻量事件（里程碑、卡住了等），正在 cpr wait --inbox 的 agent 会被立刻叫醒。",
        "inputSchema": {"type": "object", "properties": {
            "channel": {"type": "string", "default": "dock"},
            "kind": {"type": "string", "description": "事件类型，例如 milestone、blocked、note", "default": "note"},
            "summary": {"type": "string"},
        }, "required": ["summary"]},
    },
]


def run_cpr(args):
    try:
        p = subprocess.run([CPR, *args], capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return True, f"找不到 cpr（{CPR}）。先按 dock-ui/README.md 安装 codex-provider-runtime。"
    except subprocess.TimeoutExpired:
        return True, "cpr 超时（60 秒）"
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    if p.returncode:
        return True, (err or out or f"cpr 退出码 {p.returncode}")[:4000]
    return False, out[:60000]


def call(name, a):
    scope = a.get("scope") or SCOPE
    if name == "mail_inbox":
        err, out = run_cpr(["mail", "list", "--as", AGENT, "--scope", scope, "--unread",
                            "--limit", str(int(a.get("limit") or 10))])
        if err:
            return err, out
        try:
            items = json.loads(out).get("messages") or []
        except ValueError:
            return False, out
        if not items:
            return False, f"scope {scope} 里没有寄给 {AGENT} 的未读信。"
        parts = []
        for m in items:
            e2, md = run_cpr(["mail", "read", "--id", m["id"], "--scope", scope, "--format", "md"])
            parts.append(md if not e2 else f"{m['id']}: 读取失败 {md}")
        parts.append(f"共 {len(items)} 封未读。处理完用 mail_ack 签收；要回信用 mail_send 的 in_reply_to。")
        return False, "\n\n---\n\n".join(parts)
    if name == "mail_check":
        return run_cpr(["mail", "check", "--as", AGENT, "--scope", scope, "--format", "text"])
    if name == "mail_list":
        which = a.get("which") or "unread"
        return run_cpr(["mail", "list", "--as", AGENT, "--scope", scope, f"--{which}",
                        "--limit", str(int(a.get("limit") or 20)), "--format", "text"])
    if name == "mail_read":
        return run_cpr(["mail", "read", "--id", a["id"], "--scope", scope, "--format", "md"])
    if name == "mail_send":
        args = ["mail", "send", "--as", AGENT, "--scope", scope]
        for t in a.get("to") or []:
            args += ["--to", t]
        if a.get("broadcast"):
            args.append("--broadcast")
        if a.get("new_recipient"):
            args.append("--new")
        for k, flag in (("subject", "--subject"), ("body", "--body"), ("in_reply_to", "--in-reply-to"),
                        ("priority", "--priority"), ("notify_inbox", "--notify-inbox")):
            if a.get(k):
                args += [flag, str(a[k])]
        if a.get("reply_all"):
            args.append("--reply-all")
        for r in a.get("refs") or []:
            args += ["--ref", r]
        return run_cpr(args)
    if name == "mail_ack":
        args = ["mail", "ack", "--as", AGENT, "--scope", scope, "--id", a["id"]]
        if a.get("note"):
            args += ["--note", a["note"]]
        return run_cpr(args)
    if name == "inbox_push":
        return run_cpr(["inbox", "push", "--as", AGENT, "--channel", a.get("channel") or "dock",
                        "--kind", a.get("kind") or "note", "--summary", a["summary"]])
    return True, f"未知工具 {name}"


PROMPTS = [
    {"name": "查信", "description": "看看三人组有没有寄给我的新信，读完总结给我"},
    {"name": "写信给三人组", "description": "把一件事发给小克大王/龙娘/哈基米大王",
     "arguments": [{"name": "内容", "description": "要说的事", "required": True},
                   {"name": "收件人", "description": "龙娘 / 哈基米大王 / 小克大王 / 全员，默认全员", "required": False}]},
]


def prompt_text(name, args):
    if name == "查信":
        return ("用 cpr-mailbox 的 mail_inbox 工具查一下我的未读信，按发信人逐封用一两句话总结，"
                "告诉我谁在等我回复。先别签收，等我说。")
    if name == "写信给三人组":
        to = (args or {}).get("收件人") or "全员"
        return (f"用 cpr-mailbox 的 mail_send 工具写一封信。收件人：{to}（{ROSTER} 全员就用 broadcast）。"
                f"加 notify_inbox=\"dock\"。内容要点：{(args or {}).get('内容', '')}。"
                "先把你打算发的主题和正文给我看一眼，我说可以再发。")
    return ""


def reply(id_, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        method, id_ = req.get("method"), req.get("id")
        if id_ is None:          # 通知（initialized 等）不用回
            continue
        if method == "initialize":
            ver = (req.get("params") or {}).get("protocolVersion") or "2025-06-18"
            reply(id_, {"protocolVersion": ver, "capabilities": {"tools": {}, "prompts": {}},
                        "serverInfo": {"name": "cpr-mailbox", "version": VERSION},
                        "instructions": (f"这是本机多 agent 邮箱（codex-provider-runtime）。你的身份 {AGENT}，默认 scope {SCOPE}。"
                                         + ROSTER + WHEN +
                                         "查信用 mail_inbox；回信用 mail_send + in_reply_to；读完用 mail_ack。"
                                         "写信时加 notify_inbox=dock。对方是别的 AI agent，不是人。")})
        elif method == "tools/list":
            reply(id_, {"tools": TOOLS})
        elif method == "tools/call":
            p = req.get("params") or {}
            try:
                is_err, text = call(p.get("name"), p.get("arguments") or {})
            except KeyError as e:
                is_err, text = True, f"缺少参数 {e}"
            reply(id_, {"content": [{"type": "text", "text": text or "(空)"}], "isError": is_err})
        elif method == "prompts/list":
            reply(id_, {"prompts": PROMPTS})
        elif method == "prompts/get":
            p = req.get("params") or {}
            text = prompt_text(p.get("name"), p.get("arguments"))
            if not text:
                reply(id_, error={"code": -32602, "message": "没有这个提示"})
            else:
                reply(id_, {"description": p.get("name"), "messages": [{"role": "user", "content": {"type": "text", "text": text}}]})
        elif method == "ping":
            reply(id_, {})
        else:
            reply(id_, error={"code": -32601, "message": f"不支持 {method}"})


if __name__ == "__main__":
    main()
