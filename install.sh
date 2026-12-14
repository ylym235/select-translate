#!/usr/bin/env bash
# 划译 SelectTranslate v2 — 一键安装到本机 Hermes
#
#   bash install.sh
#
# 会把前端 plugin.js 与后端 plugin_api.py 放到 Hermes 对应目录，然后提示重启。

set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -n "${HERMES_HOME:-}" ]; then
  HOME_DIR="$HERMES_HOME"
elif [ -d "$LOCALAPPDATA/hermes" ]; then
  HOME_DIR="$LOCALAPPDATA/hermes"
else
  HOME_DIR="$HOME/.hermes"
fi

FE_DIR="$HOME_DIR/desktop-plugins/selection-translate"
BE_DIR="$HOME_DIR/plugins/select-translate/dashboard"

echo "Hermes home: $HOME_DIR"

mkdir -p "$FE_DIR" "$BE_DIR"

cp "$SRC/plugin.js"        "$FE_DIR/plugin.js"
cp "$SRC/backend/plugin_api.py" "$BE_DIR/plugin_api.py"
cp "$SRC/backend/manifest.json" "$BE_DIR/manifest.json"

echo ""
echo "✓ 前端 → $FE_DIR/plugin.js"
echo "✓ 后端 → $BE_DIR/plugin_api.py"
echo "✓ 清单 → $BE_DIR/manifest.json"
echo ""
echo "下一步：重启 Hermes 桌面端（后端只在启动时挂载）。"
echo "验证：curl http://127.0.0.1:<port>/api/plugins/select-translate/health"