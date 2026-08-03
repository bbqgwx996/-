#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BUILD_ROOT="$PROJECT_ROOT/work/linux-appimage"
OUTPUT_DIR="$PROJECT_ROOT/outputs/linux"
VENV_DIR="$BUILD_ROOT/venv"
APPDIR="$BUILD_ROOT/StickyTodoCN.AppDir"

case "$BUILD_ROOT" in
  "$PROJECT_ROOT"/work/*) ;;
  *) echo "Unsafe build directory: $BUILD_ROOT" >&2; exit 2 ;;
esac

rm -rf "$BUILD_ROOT"
mkdir -p "$BUILD_ROOT" "$OUTPUT_DIR"
python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install -r "$SCRIPT_DIR/requirements-linux.txt"

"$VENV_DIR/bin/python" -m unittest discover -s "$PROJECT_ROOT/tests"
"$VENV_DIR/bin/pyinstaller" \
  --noconfirm --clean --onedir --windowed \
  --name sticky-todo-cn \
  --distpath "$BUILD_ROOT/dist" \
  --workpath "$BUILD_ROOT/pyinstaller" \
  --specpath "$BUILD_ROOT" \
  --paths "$PROJECT_ROOT/src" \
  --hidden-import platform_services \
  --hidden-import sync_service \
  --hidden-import Xlib.ext.randr \
  "$PROJECT_ROOT/src/sticky_todo.py"

mkdir -p "$APPDIR/usr/bin/sticky-todo-cn" \
  "$APPDIR/usr/share/applications" \
  "$APPDIR/usr/share/icons/hicolor/scalable/apps"
cp -a "$BUILD_ROOT/dist/sticky-todo-cn/." "$APPDIR/usr/bin/sticky-todo-cn/"
cp "$SCRIPT_DIR/AppRun" "$APPDIR/AppRun"
cp "$SCRIPT_DIR/sticky-todo-cn.desktop" "$APPDIR/sticky-todo-cn.desktop"
cp "$SCRIPT_DIR/sticky-todo-cn.desktop" "$APPDIR/usr/share/applications/"
cp "$SCRIPT_DIR/sticky-todo-cn.svg" "$APPDIR/sticky-todo-cn.svg"
cp "$SCRIPT_DIR/sticky-todo-cn.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/"
chmod +x "$APPDIR/AppRun" "$APPDIR/usr/bin/sticky-todo-cn/sticky-todo-cn"

APPIMAGETOOL="${APPIMAGETOOL:-$(command -v appimagetool || true)}"
if [[ -z "$APPIMAGETOOL" ]]; then
  APPIMAGETOOL="$BUILD_ROOT/appimagetool-x86_64.AppImage"
  curl -fL --retry 3 \
    -o "$APPIMAGETOOL" \
    "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage"
  chmod +x "$APPIMAGETOOL"
fi

OUTPUT="$OUTPUT_DIR/桌面待办便签-x86_64.AppImage"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" "$APPDIR" "$OUTPUT"
chmod +x "$OUTPUT"
echo "Built: $OUTPUT"
