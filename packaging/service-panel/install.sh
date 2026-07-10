#!/bin/zsh
# 安装 service-panel 到 ~/ourworlds-release/service-panel 并注册开机自启 agent。可重复执行。
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/ourworlds-release/service-panel"
LABEL="app.ourworlds.service-panel"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PORT=8100

mkdir -p "$DEST"
cp "$SRC/panel.py" "$SRC/index.html" "$SRC/services.json" "$DEST/"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/env</string><string>python3</string>
    <string>$DEST/panel.py</string><string>$PORT</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$DEST/panel.out.log</string>
  <key>StandardErrorPath</key><string>$DEST/panel.err.log</string>
</dict></plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl enable "gui/$(id -u)/$LABEL"
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "✅ service-panel: http://127.0.0.1:$PORT"
