# Wayland layer-shell helper

`libcw2layershell.so` exposes a tiny C ABI (ABI version 2) that lets the Qt
Quick widgets window and other layer-shell surfaces use the
`zwlr_layer_shell_v1` protocol on Wayland compositors that support it. Beyond
the initial layer/screen/keyboard configuration, ABI 2 supports custom anchors,
margins, desired size, `close_on_dismissed`, and runtime geometry updates
through `cw2_layer_shell_set_geometry`. It is loaded through `ctypes` from
`src/core/windows/wayland_layer_shell.py`; when the helper or protocol is
unavailable the application keeps using a regular xdg_toplevel window.

The implementation vendors the minimal layer-shell integration from
[LayerShellQt](https://invent.kde.org/plasma/layer-shell-qt) v6.7.6 and adds:

- `src/cw2layershell.cpp`: C ABI adapter around `LayerShellQt::Window` and
  `QWindow` / `QWaylandWindow` state.
- `CMakeLists.txt`, the export header and the vendored Wayland protocol XML
  files needed to build the helper against the same Qt version bundled with
  PySide6 (currently Qt 6.10.3).

## Building

```bash
scripts/build_wayland_layer_shell.sh
```

The script downloads the minimal Qt 6.10.3 development packages into
`build/wayland-layer-shell/` and writes
`src/core/windows/native/libcw2layershell.so`. It needs CMake, a C++20
compiler, pkg-config, `wayland-client` development files, `wayland-scanner`,
and `7z` when downloading the Qt packages. To use an existing Qt 6.10.3
prefix instead:

```bash
QT6103_PREFIX=/path/to/Qt/6.10.3 \
  QT6103_ICU_DIR=/path/to/icu/libs \
  scripts/build_wayland_layer_shell.sh
```

The helper intentionally has no RPATH and resolves Qt libraries from the
running PySide6 process. Rebuild it whenever the pinned Qt/PySide6 version
changes.

## Licensing

The vendored LayerShellQt sources retain their upstream copyright headers and
are licensed under LGPL-2.1-only OR LGPL-3.0-only OR
LicenseRef-KDE-Accepted-LGPL. License texts are in `LICENSES/`. The protocol
XML files retain their upstream permissive license notices.
