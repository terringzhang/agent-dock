#!/usr/bin/env python3
"""Claude Code 状态栏脚本：把 Claude 自己上报的额度存一份给 Agent Dock，同时在状态栏显示。

在 ~/.claude/settings.json 里加：
  "statusLine": { "type": "command", "command": "python3 /绝对路径/claude-statusline.py" }
"""
import json
import os
import sys
import time
from pathlib import Path

out = Path(os.environ.get("AGENT_DOCK_QUOTA_DIR") or Path.home() / ".cache" / "agent-dock" / "quota")

try:
    data = json.load(sys.stdin)
except ValueError:
    data = {}

rl = data.get("rate_limits") or {}
wins, parts = [], []
for key, label, short in (("five_hour", "5 小时窗口", "5h"), ("seven_day", "本周", "7d")):
    w = rl.get(key) or {}
    if w.get("used_percentage") is None:
        continue
    reset = w.get("resets_at")
    if isinstance(reset, (int, float)):
        reset = reset * 1000 if reset < 1e12 else reset
    elif isinstance(reset, str):
        try:
            from datetime import datetime
            reset = datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp() * 1000
        except ValueError:
            reset = None
    wins.append({"label": label, "usedPercent": w["used_percentage"], "resetsAt": reset})
    parts.append(f"{short} 剩{100 - w['used_percentage']:.0f}%")

if wins:
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / ".claude.json.tmp"
    tmp.write_text(json.dumps({"id": "claude", "windows": wins, "updatedAt": time.time(),
                               "note": (data.get("model") or {}).get("display_name", "")}, ensure_ascii=False))
    os.replace(tmp, out / "claude.json")

print(" · ".join(parts) if parts else (data.get("model") or {}).get("display_name", ""))
