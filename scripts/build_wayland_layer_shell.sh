#!/usr/bin/env bash
# Build the native wlr-layer-shell helper against the same Qt version as PySide6.
#
# By default the script downloads the minimal Qt 6.10.3 headers/tools packages
# from download.qt.io into build/wayland-layer-shell and writes the resulting
# library to src/core/windows/native/libcw2layershell.so.
#
# Override the Qt prefix with QT6103_PREFIX=/path/to/Qt/6.10.3 (and optionally
# QT6103_ICU_DIR=/path/to/icu/libs when the Qt tools require ICU 73).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_DIR="$ROOT_DIR/native/wayland-layer-shell"
BUILD_ROOT="$ROOT_DIR/build/wayland-layer-shell"
BUILD_DIR="$BUILD_ROOT/cmake"
DOWNLOAD_DIR="$BUILD_ROOT/downloads"
QT_DIR="${QT6103_PREFIX:-$BUILD_ROOT/qt6103}"
ICU_DIR="${QT6103_ICU_DIR:-$BUILD_ROOT/qt6103-icu}"
OUTPUT_DIR="${CW2_LAYER_SHELL_OUTPUT_DIR:-$ROOT_DIR/src/core/windows/native}"

QT_PACKAGE_BASE="https://download.qt.io/online/qtsdkrepository/linux_x64/desktop/qt6_6103/qt6_6103/qt.qt6.6103.linux_gcc_64"
QT_FILE_PREFIX="6.10.3-0-202603310406"
QTBASE_FILE="${QT_FILE_PREFIX}qtbase-Linux-RHEL_9_4-GCC-Linux-RHEL_9_4-X86_64.7z"
QTBASE_SHA1="88448ff31dbacb33f14ecfe78a28a0ebcb29dbfd"
QTWAYLAND_FILE="${QT_FILE_PREFIX}qtwayland-Linux-RHEL_9_4-GCC-Linux-RHEL_9_4-X86_64.7z"
QTWAYLAND_SHA1="a8bccaa044c3505d59e7adc4906f03f85e3ad785"
ICU_FILE="${QT_FILE_PREFIX}icu-linux-Rhel8.6-x86_64.7z"
ICU_SHA1="cda990c8cf6f997e89e67925de8fc0e065f1b208"

require_tool() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "Missing required tool: $1" >&2
        exit 1
    fi
}

find_7z() {
    if command -v 7z >/dev/null 2>&1; then
        echo "7z"
    elif command -v 7zz >/dev/null 2>&1; then
        echo "7zz"
    else
        echo "Missing required tool: 7z (install p7zip-full or 7zip)" >&2
        exit 1
    fi
}

fetch_verified() {
    local url="$1"
    local destination="$2"
    local expected_sha1="$3"

    mkdir -p "$(dirname "$destination")"
    if [[ -f "$destination" ]] && echo "$expected_sha1  $destination" | sha1sum -c --status; then
        return
    fi

    rm -f "$destination"
    echo "Downloading $(basename "$destination")..."
    curl -fL --retry 3 --retry-delay 2 -o "$destination.part" "$url"
    echo "$expected_sha1  $destination.part" | sha1sum -c --status || {
        echo "Checksum mismatch for $url" >&2
        rm -f "$destination.part"
        exit 1
    }
    mv "$destination.part" "$destination"
}

need_qt_download=0
if [[ ! -f "$QT_DIR/lib/cmake/Qt6/Qt6Config.cmake" || ! -f "$QT_DIR/lib/cmake/Qt6WaylandClient/Qt6WaylandClientConfig.cmake" ]]; then
    need_qt_download=1
fi

if [[ $need_qt_download -eq 1 && -n "${QT6103_PREFIX:-}" ]]; then
    echo "QT6103_PREFIX does not contain a complete Qt 6.10.3 + QtWaylandClient development prefix: $QT_DIR" >&2
    exit 1
fi

BUILD_LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}"
if [[ -n "${QT6103_ICU_DIR:-}" || -d "$ICU_DIR" ]]; then
    BUILD_LD_LIBRARY_PATH="$ICU_DIR${BUILD_LD_LIBRARY_PATH:+:$BUILD_LD_LIBRARY_PATH}"
fi

if [[ $need_qt_download -eq 1 ]]; then
    require_tool curl
    require_tool sha1sum
    require_tool cmake
    require_tool pkg-config
    SEVEN_ZIP="$(find_7z)"

    fetch_verified "$QT_PACKAGE_BASE/$QTBASE_FILE" "$DOWNLOAD_DIR/$QTBASE_FILE" "$QTBASE_SHA1"
    fetch_verified "$QT_PACKAGE_BASE/$QTWAYLAND_FILE" "$DOWNLOAD_DIR/$QTWAYLAND_FILE" "$QTWAYLAND_SHA1"
    fetch_verified "$QT_PACKAGE_BASE/$ICU_FILE" "$DOWNLOAD_DIR/$ICU_FILE" "$ICU_SHA1"

    mkdir -p "$QT_DIR"
    # Newer 7-Zip releases refuse the unversioned Qt6Sql/Qt6Test symlinks
    # (they point at other symlinks) and exit with a fatal error even though
    # the rest of the archive is fine. We do not link those modules, so skip
    # them to keep extraction reliable across 7-Zip versions.
    "$SEVEN_ZIP" x -y -o"$QT_DIR" "$DOWNLOAD_DIR/$QTBASE_FILE" \
        '-x!lib/libQt6Sql.so' '-x!lib/libQt6Test.so' >/dev/null
    "$SEVEN_ZIP" x -y -o"$QT_DIR" "$DOWNLOAD_DIR/$QTWAYLAND_FILE" >/dev/null

    mkdir -p "$ICU_DIR"
    "$SEVEN_ZIP" x -y -o"$ICU_DIR" "$DOWNLOAD_DIR/$ICU_FILE" >/dev/null

    BUILD_LD_LIBRARY_PATH="$ICU_DIR${BUILD_LD_LIBRARY_PATH:+:$BUILD_LD_LIBRARY_PATH}"
fi

require_tool cmake
require_tool pkg-config
require_tool wayland-scanner
pkg-config --exists wayland-client || {
    echo "Missing wayland-client development files (pkg-config wayland-client)" >&2
    exit 1
}

export LD_LIBRARY_PATH="$BUILD_LD_LIBRARY_PATH"

# Reuse Ninja when available and supported by CMake; otherwise let CMake pick.
if command -v ninja >/dev/null 2>&1; then
    GENERATOR_ARGS=(-G Ninja)
else
    GENERATOR_ARGS=()
fi

cmake -S "$PROJECT_DIR" -B "$BUILD_DIR" \
    "${GENERATOR_ARGS[@]}" \
    -DCMAKE_PREFIX_PATH="$QT_DIR" \
    -DCMAKE_BUILD_TYPE=Release \
    -DQT_NO_PRIVATE_MODULE_WARNING=ON
cmake --build "$BUILD_DIR" --config Release

LIBRARY_PATH="$BUILD_DIR/libcw2layershell.so"
if [[ ! -f "$LIBRARY_PATH" ]]; then
    echo "Build completed but $LIBRARY_PATH was not produced" >&2
    exit 1
fi

mkdir -p "$OUTPUT_DIR"
install -m 755 "$LIBRARY_PATH" "$OUTPUT_DIR/libcw2layershell.so"
echo "Built Wayland layer-shell helper: $OUTPUT_DIR/libcw2layershell.so"
