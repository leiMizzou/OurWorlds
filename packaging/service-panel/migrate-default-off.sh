#!/bin/zsh
# 一次性迁移：registry 内全部服务 launchctl disable（不杀运行中的进程，重启后生效）；
# 删除两个重复 agent（备份到 ~/Library/LaunchAgents/removed-<date>/）。可重复执行。
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
UID_=$(id -u)
BACKUP="$HOME/Library/LaunchAgents/removed-$(date +%Y%m%d)"

echo "== 1/2 全部服务改为默认不自启 =="
python3 -c "import json;print('\n'.join(s['label'] for c in json.load(open('$SRC/services.json'))['categories'] for s in c['services']))" |
while read -r label; do
  launchctl disable "gui/$UID_/$label" && echo "  disabled: $label"
done

echo "== 2/2 清理重复 agent =="
mkdir -p "$BACKUP"
for label in app.screening2026.tunnel com.ollama.serve; do
  plist="$HOME/Library/LaunchAgents/$label.plist"
  [ -f "$plist" ] || { echo "  (已不存在: $label)"; continue; }
  launchctl bootout "gui/$UID_/$label" 2>/dev/null || true
  launchctl disable "gui/$UID_/$label" || true
  mv "$plist" "$BACKUP/" && echo "  removed: $label (备份于 $BACKUP)"
done
echo "✅ 迁移完成。当前运行中的服务不受影响；重启后除面板外全部默认关闭。"
