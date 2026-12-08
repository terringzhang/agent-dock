#!/bin/sh
# 编译 Agent Dock 挂件：生成 dock-ui/AgentDock.app（本机自签名）
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
DOCK_DIR="$(dirname "$HERE")"
# 挂件运行时去哪找 server.py；install.sh 会指到 ~/Library/Application Support/agent-dock（桌面文件夹受隐私保护）
RUN_DIR="${AGENTDOCK_DIR:-$DOCK_DIR}"
APP="$DOCK_DIR/AgentDock.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
xcrun swiftc -O -swift-version 5 -o "$APP/Contents/MacOS/AgentDock" "$HERE/AgentDock.swift" \
  -framework Cocoa -framework WebKit -framework ServiceManagement 2>&1 | grep -v "^$" || true
[ -x "$APP/Contents/MacOS/AgentDock" ] || { echo "编译失败"; exit 1; }

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Agent Dock</string>
  <key>CFBundleDisplayName</key><string>Agent Dock</string>
  <key>CFBundleIdentifier</key><string>local.agentdock.widget</string>
  <key>CFBundleExecutable</key><string>AgentDock</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>AgentDockDir</key><string>$RUN_DIR</string>
</dict></plist>
PLIST

codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "已生成 $APP"
