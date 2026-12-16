#!/usr/bin/env bash
# 划译 Global · 一键安装到本机 Hermes（只针对 Windows）
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -n "${HERMES_HOME:-}" ]; then
  HOME_DIR="$HERMES_HOME"
elif [ -d "${LOCALAPPDATA:-}/hermes" ]; then
  HOME_DIR="${LOCALAPPDATA}/hermes"
else
  HOME_DIR="$HOME/.hermes"
fi

DIR="$HOME_DIR/scripts/translate_daemon"
mkdir -p "$DIR"

cp "$SRC/selection.py"          "$DIR/selection.py"
cp "$SRC/translate_daemon.py"   "$DIR/translate_daemon.py"
cp "$SRC/启动.bat"               "$DESKTOP/划译-启动.bat" 2>/dev/null || \
  echo "注意：没有桌面路径，启动.bat 未复制到桌面"

echo ""
echo "✓ 文件已安装到 $DIR"
echo "  双击桌面上「划译-启动.bat」即可使用"
echo ""
echo "如果缺依赖："
echo "  uv pip install --python \"Hermes venv 里的 python.exe\" comtypes uiautomation pyyaml pywin32"
echo "  (OCR 可选项) uv pip install rapidocr-onnxruntime"
echo ""
echo "测试：python translate_daemon.py --test"