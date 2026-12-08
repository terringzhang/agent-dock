#!/usr/bin/env python3
"""Agent Dock 后端：只读地盯着 codex-provider-runtime (cpr) 的状态目录，把信息流和额度推给页面。

信息流来源（全部只读，不写 cpr 的任何文件）：
  - mail      <state>/mail/<scope>/messages.jsonl   from -> to[] / 广播
  - inbox     <state>/inboxes/<hash>.jsonl          sender -> 频道监听者（看 cursors/ 里谁订了这个频道）
  - codex     ~/.codex/sessions/**/rollout-*.jsonl  外部 agent 用 `cpr --external --as X send` 发给 Codex 的消息
                                                    （cpr 会在正文前加 "[From X, an external agent, ...]"），
                                                    以及 `--reply-to` 回传的 "[Codex task result: ...]"
额度来源：
  - Codex     本机 `codex app-server` 的 account/rateLimits/read（用你自己的登录，只读）
  - Gemini    `agy usage --json`（Antigravity 自带的额度查询，不跑模型）
  - 其他      ~/.cache/agent-dock/quota/<agent>.json（claude-statusline.py 会写 Claude 的）

用法：python3 server.py [--port 8765] [--state-dir DIR] [--no-codex-quota]
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import select
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUOTA_DIR = Path(os.environ.get("AGENT_DOCK_QUOTA_DIR") or Path.home() / ".cache" / "agent-dock" / "quota")
EXTERNAL_RE = re.compile(r"^\[From (.+?), an external agent, via codex-provider-runtime\.\]\s*", re.S)
RESULT_RE = re.compile(r"^\[Codex task result: provider=([^,]*), thread=([^,]*), turn=[^,]*, status=([^\]]*)\]\s*", re.S)


# ---------------------------------------------------------------- state dir
def resolve_state_dir(explicit: str | None) -> tuple[Path, str]:
    """优先问装好的 cpr 自己（v0.4 起 mail/inbox/presence 放在 busDir）；没装就按 cpr 的优先级自己算。"""
    if explicit:
        return Path(explicit).expanduser().resolve(), "cli"
    try:
        out = subprocess.run(["cpr", "config", "show"], capture_output=True, text=True, timeout=15)
        cfg = json.loads(out.stdout)
        bus = cfg.get("effectiveBusDir") or cfg.get("effectiveStateDir")
        if bus:
            return Path(bus), f"cpr config（{cfg.get('busSource') or cfg.get('stateSource')}）"
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    if os.environ.get("CPR_BUS_DIR"):
        return Path(os.environ["CPR_BUS_DIR"]).expanduser().resolve(), "env CPR_BUS_DIR"
    if os.environ.get("CPR_STATE_DIR"):
        return Path(os.environ["CPR_STATE_DIR"]).expanduser().resolve(), "env"
    cfg = Path(os.environ.get("CPR_CONFIG_FILE") or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "cpr" / "config.json")
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        sd = data.get("busDir") or data.get("stateDir")
        if sd:
            return Path(sd).expanduser().resolve(), "config"
    except (OSError, ValueError):
        pass
    codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    return (codex_home / "provider-runtime").resolve(), "default"


# ---------------------------------------------------------------- identities
class Agents:
    """cpr 的身份是自由文本（--as main / perf-data / Antigravity）。这里把它映射到 dock 上的图标。"""

    def __init__(self, cfg_path: Path):
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.list: list[dict] = cfg["agents"]
        self.channels: dict[str, list[str]] = cfg.get("channels", {})
        self.lock = threading.Lock()

    def resolve(self, name: str | None) -> tuple[str, bool]:
        """返回 (agent id, 是否新建)。"""
        if not name:
            return "unknown", False
        low = name.casefold()
        with self.lock:
            for a in self.list:
                if a["id"] == low or any(m.casefold() in low for m in a.get("match", [])):
                    return a["id"], False
            aid = "x-" + re.sub(r"[^a-z0-9一-鿿]+", "-", low).strip("-")[:24]
            if any(a["id"] == aid for a in self.list):
                return aid, False
            self.list.append({"id": aid, "nick": name, "tool": "cpr 身份", "icon": "generic", "match": [name]})
            return aid, True

    def get(self, aid: str) -> dict | None:
        return next((a for a in self.list if a["id"] == aid), None)

    def ids(self) -> list[str]:
        return [a["id"] for a in self.list]


# ---------------------------------------------------------------- hub
class Hub:
    def __init__(self, agents: Agents):
        self.agents = agents
        self.subs: list[queue.Queue] = []
        self.history: list[dict] = []
        self.quota: dict[str, dict] = {}
        self.presence: dict | None = None
        self.lock = threading.Lock()

    def publish(self, ev: dict, *, keep: bool = True):
        with self.lock:
            if ev["type"] == "handoff" and keep:
                self.history = (self.history + [ev])[-30:]
            if ev["type"] == "quota":
                self.quota[ev["id"]] = ev
            if ev["type"] == "presence":
                self.presence = ev
            subs = list(self.subs)
        for q in subs:
            q.put(ev)

    def subscribe(self) -> tuple[queue.Queue, list[dict]]:
        q: queue.Queue = queue.Queue()
        with self.lock:
            self.subs.append(q)
            snap = [{"type": "hello", "agents": self.agents.list}]
            snap += list(self.quota.values())
            if self.presence:
                snap.append(self.presence)
            snap += [{**h, "replay": True} for h in self.history]
        return q, snap

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)


# ---------------------------------------------------------------- tailing
class Tail:
    """追加写的 jsonl：记住每个文件读到哪里。首次见到的文件，只回放最后几行到历史。"""

    def __init__(self):
        self.pos: dict[Path, int] = {}
        self.warm = False     # 第一轮扫描结束后置 True：之后新出现的文件从头实时读

    def read(self, path: Path, *, backlog: int = 0) -> tuple[list[dict], bool]:
        try:
            size = path.stat().st_size
        except OSError:
            return [], False
        first = path not in self.pos and not self.warm
        start = self.pos.get(path, 0)
        if size < start:          # 被 cpr gc 截短过
            start = 0
        if size == start:
            self.pos[path] = size
            return [], first
        with path.open("rb") as f:
            f.seek(start)
            chunk = f.read(size - start)
        end = chunk.rfind(b"\n")
        if end < 0:
            return [], first
        self.pos[path] = start + end + 1
        rows = []
        for line in chunk[: end + 1].splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
        if first:
            rows = rows[-backlog:] if backlog else []
        return rows, first


def preview(text: str | None, n: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


class Watcher(threading.Thread):
    def __init__(self, hub: Hub, state: Path, codex_sessions: Path):
        super().__init__(daemon=True)
        self.hub, self.state, self.codex_sessions = hub, state, codex_sessions
        self.tail = Tail()
        self.started = time.time()

    # -- helpers
    def aid(self, name):
        aid, new = self.hub.agents.resolve(name)
        if new:
            self.hub.publish({"type": "agent", "agent": self.hub.agents.get(aid)})
        return aid

    def emit(self, *, sender, to, text, kind, via, ts, replay=False, **extra):
        frm = self.aid(sender)
        targets = [t for t in dict.fromkeys(to) if t and t != frm]
        if not targets:
            return
        ev = {"type": "handoff", "from": frm, "to": targets, "text": text, "kind": kind, "via": via,
              "ts": ts or time.time(), "fromName": sender, **extra}
        if replay:
            with self.hub.lock:
                self.hub.history = (self.hub.history + [{**ev}])[-30:]
                self.hub.history.sort(key=lambda e: e["ts"])
        else:
            self.hub.publish(ev)

    def channel_listeners(self, channel: str) -> list[str]:
        if channel in self.hub.agents.channels:
            return [self.aid(n) for n in self.hub.agents.channels[channel]]
        out = []
        for f in (self.state / "cursors").glob("*.json"):
            try:
                c = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if channel in (c.get("inboxes") or {}):
                out.append(self.aid(c.get("consumer")))
        return out

    # -- sources
    def scan_mail(self):
        for path in (self.state / "mail").glob("*/messages.jsonl"):
            rows, first = self.tail.read(path, backlog=10)
            for m in rows:
                broadcast = "*" in (m.get("to") or [])
                to = self.hub.agents.ids() if broadcast else [self.aid(t) for t in m.get("to") or []]
                kind = "blocking" if m.get("priority") == "blocking" else "reply" if m.get("inReplyTo") else "broadcast" if broadcast else "mail"
                text = m.get("subject") or ""
                if m.get("body"):
                    text = f"{text} — {preview(m['body'])}" if text else preview(m["body"])
                self.emit(sender=m.get("from"), to=to, text=text, kind=kind, via="mail", ts=m.get("ts"),
                          replay=first, scope=path.parent.name, ref=m.get("id"))

    def scan_inbox(self):
        for path in (self.state / "inboxes").glob("*.jsonl"):
            rows, first = self.tail.read(path, backlog=10)
            for e in rows:
                if e.get("kind") == "mail" and (e.get("payload") or {}).get("mailId"):
                    continue    # --notify-inbox 的门铃指针，信本身已经在 mail 里显示过
                ch = e.get("channel") or "?"
                to = self.channel_listeners(ch) or self.hub.agents.ids()
                self.emit(sender=e.get("sender") or "script", to=to, text=preview(e.get("summary")),
                          kind=e.get("kind") or "inbox", via="inbox", ts=e.get("ts"), replay=first, channel=ch)

    def scan_codex(self):
        if not self.codex_sessions.is_dir():
            return
        cutoff = time.time() - 6 * 3600
        day_dirs = sorted(self.codex_sessions.glob("*/*/*"))[-2:]
        for d in day_dirs:
            for path in d.glob("rollout-*.jsonl"):
                try:
                    if path.stat().st_mtime < cutoff:
                        continue
                except OSError:
                    continue
                rows, first = self.tail.read(path, backlog=200)
                for r in rows:
                    p = r.get("payload") or {}
                    if r.get("type") != "response_item" or p.get("type") != "message" or p.get("role") != "user":
                        continue
                    text = "".join(c.get("text", "") for c in p.get("content") or [] if c.get("type") == "input_text")
                    ts = _iso(r.get("timestamp"))
                    if first and ts and ts < self.started - 3600:
                        continue
                    m = EXTERNAL_RE.match(text)
                    if m:
                        self.emit(sender=m.group(1), to=["codex"], text=preview(text[m.end():]), kind="send",
                                  via="codex", ts=ts, replay=first)
                        continue
                    m = RESULT_RE.match(text)
                    if m:
                        self.emit(sender=f"codex@{m.group(1)}", to=["codex"], text=f"[{m.group(3)}] " + preview(text[m.end():]),
                                  kind="reply", via="codex", ts=ts, replay=first)

    def scan_presence(self):
        """v0.4 presence/：谁挂着 wait --inbox 在线监听。按 agent 合并，有一个实例在监听就算在线。"""
        now = time.time()
        best: dict[str, dict] = {}
        rank = {"armed": 2, "recent": 1, "stale": 0}
        for f in (self.state / "presence").glob("*.json"):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not r.get("agent"):
                continue
            age = now - float(r.get("lastSeen") or 0)
            ttl = float(r.get("ttl") or 300)
            st = "stale"
            if r.get("armed"):
                pid = r.get("pid")
                alive = isinstance(pid, int) and _pid_alive(pid)
                st = "armed" if (alive or age <= ttl) else "stale"
            elif age <= ttl:
                st = "recent"
            aid = self.aid(r["agent"])
            cur = best.get(aid)
            if not cur or rank[st] > rank[cur["state"]]:
                best[aid] = {"state": st, "channels": r.get("channels") or [], "harness": r.get("harness"), "name": r["agent"]}
        snap = json.dumps(best, sort_keys=True, ensure_ascii=False)
        if snap != getattr(self, "_presence_snap", None):
            self._presence_snap = snap
            self.hub.publish({"type": "presence", "agents": best})

    def run(self):
        while True:
            for fn in (self.scan_mail, self.scan_inbox, self.scan_codex, self.scan_presence):
                try:
                    fn()
                except Exception as error:      # 一个来源坏了不影响其他
                    print(f"[watch] {fn.__name__}: {error}")
            self.tail.warm = True
            time.sleep(0.5)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _iso(s):
    if not s:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ---------------------------------------------------------------- quota
def codex_rate_limits(timeout=20) -> dict | None:
    p = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    try:
        def send(o):
            p.stdin.write(json.dumps(o) + "\n")
            p.stdin.flush()

        def recv(want):
            end = time.time() + timeout
            while time.time() < end:
                r, _, _ = select.select([p.stdout], [], [], max(0, end - time.time()))
                if not r:
                    return None
                line = p.stdout.readline()
                if not line:
                    return None
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("id") == want:
                    return m
            return None

        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "agent-dock", "version": "0.1"}}})
        if not recv(1):
            return None
        send({"method": "initialized"})
        send({"id": 2, "method": "account/rateLimits/read", "params": {}})
        m = recv(2)
        return (m or {}).get("result")
    finally:
        p.terminate()
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()


def agy_usage(timeout=30) -> dict | None:
    """`agy usage --json`：Antigravity 自己的额度查询，不跑模型。"""
    try:
        out = subprocess.run(["agy", "usage", "--json"], capture_output=True, text=True, timeout=timeout)
        d = json.loads(out.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    return d if d.get("status") == "SUCCESS" else None


def _iso_ms(s):
    t = _iso(s)
    return t * 1000 if t and t > 86400 else None     # 1970-01-01 表示这个桶还没开始计时


def window_label(mins):
    if not mins:
        return "额度"
    if mins % 10080 == 0:
        return "本周" if mins == 10080 else f"{mins // 10080} 周"
    if mins % 1440 == 0:
        return f"{mins // 1440} 天"
    return f"{mins // 60} 小时窗口" if mins % 60 == 0 else f"{mins} 分钟窗口"


class QuotaPoller(threading.Thread):
    def __init__(self, hub: Hub, codex: bool, agy: bool, every: int):
        super().__init__(daemon=True)
        self.hub, self.codex, self.agy, self.every = hub, codex, agy, every
        self.file_mtimes: dict[Path, float] = {}

    def poll_codex(self):
        res = codex_rate_limits()
        if not res:
            self.hub.publish({"type": "quota", "id": "codex", "status": "offline", "windows": [], "note": "codex app-server 没有响应"})
            return
        rl = res.get("rateLimits") or {}
        wins = []
        for key in ("primary", "secondary"):
            w = rl.get(key)
            if w:
                wins.append({"label": window_label(w.get("windowDurationMins")), "usedPercent": w.get("usedPercent", 0),
                             "resetsAt": (w.get("resetsAt") or 0) * 1000 or None})
        limited = bool(rl.get("rateLimitReachedType")) or any(w["usedPercent"] >= 100 for w in wins)
        extra = (res.get("rateLimitResetCredits") or {}).get("availableCount")
        note = f"{rl.get('planType', '')} 套餐" + (f" · 有 {extra} 次免费重置" if extra else "")
        self.hub.publish({"type": "quota", "id": "codex", "status": "limited" if limited else "idle", "windows": wins, "note": note.strip(" ·")})

    def poll_agy(self):
        res = agy_usage()
        if not res:
            self.hub.publish({"type": "quota", "id": "gemini", "status": "offline", "windows": [], "note": "agy usage 没有返回"})
            return
        wins = []
        names = {"weekly": "本周", "5h": "5 小时窗口"}
        short = {"weekly": "周", "5h": "5h"}
        for g in (res.get("command") or {}).get("data", {}).get("groups", []):
            gem = g.get("name", "").lower().startswith("gemini")
            for b in g.get("buckets", []):
                label = names.get(b.get("window"), b.get("name", ""))
                wins.append({"label": label if gem else f"agy·Claude/GPT {short.get(b.get('window'), '')}",
                             "usedPercent": round(100 * (1 - float(b.get("remaining_fraction", 1))), 1),
                             "resetsAt": _iso_ms(b.get("reset_time")), "gauge": gem})
        main = [w for w in wins if w["gauge"]]
        limited = any(w["usedPercent"] >= 100 for w in main)
        self.hub.publish({"type": "quota", "id": "gemini", "status": "limited" if limited else "idle", "windows": wins,
                          "note": "同组模型共用额度，按 token 成本扣"})

    def poll_files(self):
        if not QUOTA_DIR.is_dir():
            return
        for f in QUOTA_DIR.glob("*.json"):
            try:
                mt = f.stat().st_mtime
                if self.file_mtimes.get(f) == mt:
                    continue
                self.file_mtimes[f] = mt
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            aid, _ = self.hub.agents.resolve(d.get("id") or f.stem)
            stale = time.time() - mt > 6 * 3600
            wins = d.get("windows") or []
            limited = any((w.get("usedPercent") or 0) >= 100 for w in wins)
            note = d.get("note") or ""
            if stale:
                note = (note + " · " if note else "") + "数据超过 6 小时没更新"
            self.hub.publish({"type": "quota", "id": aid, "status": "limited" if limited else "idle", "windows": wins, "note": note})

    def run(self):
        last_codex = last_agy = 0.0
        while True:
            self.poll_files()
            if self.agy and time.time() - last_agy > self.every:
                last_agy = time.time()
                try:
                    self.poll_agy()
                except Exception as error:
                    print(f"[quota] agy: {error}")
            if self.codex and time.time() - last_codex > self.every:
                last_codex = time.time()
                try:
                    self.poll_codex()
                except Exception as error:
                    print(f"[quota] codex: {error}")
            time.sleep(2)


# ---------------------------------------------------------------- http
def make_handler(hub: Hub, info: dict):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                body = (HERE / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/api/info":
                body = json.dumps(info, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif path == "/api/events":
                self.sse()
            else:
                self.send_error(404)

        def sse(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            q, snap = hub.subscribe()
            try:
                for ev in snap:
                    self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15)
                        self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode())
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                hub.unsubscribe(q)

    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--state-dir")
    ap.add_argument("--agents", default=str(HERE / "agents.json"))
    ap.add_argument("--no-codex-quota", action="store_true")
    ap.add_argument("--no-agy-quota", action="store_true")
    ap.add_argument("--quota-every", type=int, default=120, help="Codex / agy 额度刷新间隔（秒）")
    args = ap.parse_args()

    state, source = resolve_state_dir(args.state_dir)
    codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    hub = Hub(Agents(Path(args.agents)))
    info = {"stateDir": str(state), "stateSource": source, "stateExists": state.is_dir(),
            "codexSessions": str(codex_home / "sessions"), "quotaDir": str(QUOTA_DIR)}
    Watcher(hub, state, codex_home / "sessions").start()
    QuotaPoller(hub, not args.no_codex_quota, not args.no_agy_quota, args.quota_every).start()

    print(f"cpr 总线目录: {state}  (来源: {source}{'' if state.is_dir() else '，目前还不存在，会等它出现'})")
    print(f"打开 http://127.0.0.1:{args.port}")
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(hub, info))
    httpd.daemon_threads = True          # 打开的事件流不挡 Ctrl-C
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
