#!/bin/sh
# 把面板后端、Chat 桥和挂件装到不受隐私保护的位置。改完代码再跑一次就行。
#   运行文件 → ~/Library/Application Support/agent-dock/
#   挂件     → ~/Applications/AgentDock.app
# 原因：macOS 不让 Claude 桌面 App、AgentDock 这类应用读「桌面」文件夹（Operation not permitted）。
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
RUN="$HOME/Library/Application Support/agent-dock"
mkdir -p "$RUN"
cp "$HERE/server.py" "$HERE/index.html" "$HERE/agents.json" "$HERE/cpr-mcp.py" "$RUN/"
echo "已同步运行文件到 $RUN"

if [ "$1" != "--no-widget" ]; then
  AGENTDOCK_DIR="$RUN" sh "$HERE/widget/build.sh"
  pkill -x AgentDock 2>/dev/null || true
  rm -rf "$HOME/Applications/AgentDock.app"
  mkdir -p "$HOME/Applications"
  mv "$HERE/AgentDock.app" "$HOME/Applications/AgentDock.app"
  echo "已安装 ~/Applications/AgentDock.app"
fi

# 重启后端，让它用新文件
pkill -f "agent-dock/server.py" 2>/dev/null || true
pkill -f "dock-ui/server.py" 2>/dev/null || true
[ "$1" != "--no-widget" ] && open "$HOME/Applications/AgentDock.app" && echo "挂件已启动（它会自己拉起后端）"
exit 0
