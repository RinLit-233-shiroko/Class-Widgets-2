"""Optional native wlr-layer-shell integration for the widgets window.

The helper library in ``native/wayland-layer-shell`` wraps the Qt 6.10
WaylandClient private API and exposes a small C ABI.  It is loaded lazily so
non-Wayland platforms (and Wayland sessions without layer-shell) keep using the
regular xdg_toplevel window.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from PySide6.QtGui import QWindow

LAYER_BACKGROUND = 0
LAYER_BOTTOM = 1
LAYER_TOP = 2
LAYER_OVERLAY = 3

ANCHOR_TOP = 1
ANCHOR_BOTTOM = 2
ANCHOR_LEFT = 4
ANCHOR_RIGHT = 8
ANCHOR_ALL = ANCHOR_TOP | ANCHOR_BOTTOM | ANCHOR_LEFT | ANCHOR_RIGHT

KEYBOARD_NONE = 0
KEYBOARD_EXCLUSIVE = 1
KEYBOARD_ON_DEMAND = 2

EXPECTED_ABI_VERSION = 2
_LIBRARY_NAME = "libcw2layershell.so"
_library: ctypes.CDLL | None = None
_library_load_attempted = False


def _library_candidates() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get("CW2_LAYER_SHELL_LIBRARY", "").strip()
    if override:
        candidates.append(Path(override).expanduser())

    module_dir = Path(__file__).resolve().parent / "native"
    candidates.append(module_dir / _LIBRARY_NAME)

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "src" / "core" / "windows" / "native" / _LIBRARY_NAME)

    seen: set[Path] = set()
    unique: list[Path] = []
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        unique.append(candidate)
    return unique


def _configure_signatures(lib: ctypes.CDLL) -> None:
    pointer = ctypes.c_void_p
    lib.cw2_layer_shell_abi_version.argtypes = []
    lib.cw2_layer_shell_abi_version.restype = ctypes.c_int
    lib.cw2_layer_shell_version.argtypes = [pointer]
    lib.cw2_layer_shell_version.restype = ctypes.c_int
    lib.cw2_layer_shell_is_wayland.argtypes = [pointer]
    lib.cw2_layer_shell_is_wayland.restype = ctypes.c_int
    lib.cw2_layer_shell_is_supported.argtypes = [pointer]
    lib.cw2_layer_shell_is_supported.restype = ctypes.c_int
    lib.cw2_layer_shell_is_active.argtypes = [pointer]
    lib.cw2_layer_shell_is_active.restype = ctypes.c_int
    lib.cw2_layer_shell_attach.argtypes = [
        pointer,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
    ]
    lib.cw2_layer_shell_attach.restype = ctypes.c_int
    lib.cw2_layer_shell_detach.argtypes = [pointer]
    lib.cw2_layer_shell_detach.restype = ctypes.c_int
    lib.cw2_layer_shell_set_geometry.argtypes = [
        pointer,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
    ]
    lib.cw2_layer_shell_set_geometry.restype = ctypes.c_int
    lib.cw2_layer_shell_set_layer.argtypes = [pointer, ctypes.c_int]
    lib.cw2_layer_shell_set_layer.restype = ctypes.c_int
    lib.cw2_layer_shell_set_keyboard_interactivity.argtypes = [pointer, ctypes.c_int]
    lib.cw2_layer_shell_set_keyboard_interactivity.restype = ctypes.c_int
    lib.cw2_layer_shell_set_screen.argtypes = [pointer, ctypes.c_char_p]
    lib.cw2_layer_shell_set_screen.restype = ctypes.c_int
    lib.cw2_layer_shell_set_activate_on_show.argtypes = [pointer, ctypes.c_int]
    lib.cw2_layer_shell_set_activate_on_show.restype = ctypes.c_int


def _load_library() -> ctypes.CDLL | None:
    global _library, _library_load_attempted
    if _library_load_attempted:
        return _library
    _library_load_attempted = True

    if not sys.platform.startswith("linux"):
        return None

    for candidate in _library_candidates():
        if not candidate.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(candidate), mode=getattr(ctypes, "RTLD_LOCAL", 0))
            _configure_signatures(lib)
            abi_version = int(lib.cw2_layer_shell_abi_version())
        except (OSError, AttributeError) as exc:
            logger.warning("Failed to load Wayland layer-shell library {}: {}", candidate, exc)
            continue
        if abi_version != EXPECTED_ABI_VERSION:
            logger.warning(
                "Ignoring Wayland layer-shell library {} with incompatible ABI version {} (expected {})",
                candidate,
                abi_version,
                EXPECTED_ABI_VERSION,
            )
            continue
        _library = lib
        logger.info("Loaded Wayland layer-shell native library: {}", candidate)
        return _library

    logger.info("Wayland layer-shell native library is not installed; using standard Wayland window")
    return None


def _window_pointer(window: QWindow | None) -> int | None:
    if window is None:
        return None
    try:
        import shiboken6

        pointers = shiboken6.getCppPointer(window)
    except Exception:
        return None
    if not pointers:
        return None
    address = int(pointers[0])
    return address or None


class WaylandLayerShell:
    """Thin, defensive ctypes wrapper around the native layer-shell helper."""

    def __init__(self, window: QWindow, lib: ctypes.CDLL):
        self._window: QWindow | None = window
        self._lib = lib
        self._version = 0
        pointer = _window_pointer(window)
        if pointer is not None:
            try:
                self._version = int(self._lib.cw2_layer_shell_version(pointer))
            except Exception:
                self._version = 0

    @classmethod
    def create_for_window(cls, window: QWindow | None) -> WaylandLayerShell | None:
        if window is None or not sys.platform.startswith("linux"):
            return None

        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() != "wayland":
            return None

        lib = _load_library()
        if lib is None:
            return None

        adapter = cls(window, lib)
        if not adapter.available:
            logger.info(
                "Wayland layer-shell protocol (zwlr_layer_shell_v1) is not available; "
                "using standard Wayland window"
            )
            return None

        logger.info("Wayland layer-shell protocol supported (version {})", adapter.version)
        return adapter

    @property
    def version(self) -> int:
        return self._version

    @property
    def available(self) -> bool:
        return self._version > 0 and self._window is not None

    def release(self) -> None:
        self._window = None

    def _pointer(self) -> int | None:
        return _window_pointer(self._window)

    def is_active(self) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        try:
            return bool(self._lib.cw2_layer_shell_is_active(pointer))
        except Exception:
            logger.exception("Failed to query Wayland layer-shell state")
            return False

    def attach(
        self,
        *,
        layer: int = LAYER_TOP,
        keyboard_interactivity: int = KEYBOARD_ON_DEMAND,
        screen_name: str | None = None,
        scope: str = "class-widgets",
        anchors: int = ANCHOR_ALL,
        exclusive_zone: int = 0,
        activate_on_show: bool = False,
        margins: tuple[int, int, int, int] = (0, 0, 0, 0),
        size: tuple[int, int] | None = None,
        close_on_dismissed: bool = False,
    ) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        margin_top, margin_right, margin_bottom, margin_left = margins
        width, height = size if size is not None else (0, 0)
        try:
            screen_bytes = screen_name.encode("utf-8") if screen_name else None
            ok = self._lib.cw2_layer_shell_attach(
                pointer,
                scope.encode("utf-8"),
                int(layer),
                int(anchors),
                int(exclusive_zone),
                int(keyboard_interactivity),
                1 if activate_on_show else 0,
                screen_bytes,
                int(margin_top),
                int(margin_right),
                int(margin_bottom),
                int(margin_left),
                int(width),
                int(height),
                1 if close_on_dismissed else 0,
            )
            return bool(ok)
        except Exception:
            logger.exception("Failed to attach Wayland layer-shell surface")
            return False

    def set_geometry(
        self,
        *,
        anchors: int,
        margins: tuple[int, int, int, int] = (0, 0, 0, 0),
        size: tuple[int, int] | None = None,
    ) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        margin_top, margin_right, margin_bottom, margin_left = margins
        width, height = size if size is not None else (0, 0)
        try:
            ok = self._lib.cw2_layer_shell_set_geometry(
                pointer,
                int(anchors),
                int(margin_top),
                int(margin_right),
                int(margin_bottom),
                int(margin_left),
                int(width),
                int(height),
            )
            return bool(ok)
        except Exception:
            logger.exception("Failed to update Wayland layer-shell geometry")
            return False

    def detach(self) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        try:
            return bool(self._lib.cw2_layer_shell_detach(pointer))
        except Exception:
            logger.exception("Failed to detach Wayland layer-shell surface")
            return False

    def set_layer(self, layer: int) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        try:
            return bool(self._lib.cw2_layer_shell_set_layer(pointer, int(layer)))
        except Exception:
            logger.exception("Failed to change Wayland layer-shell layer")
            return False

    def set_keyboard_interactivity(self, interactivity: int) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        try:
            return bool(
                self._lib.cw2_layer_shell_set_keyboard_interactivity(pointer, int(interactivity))
            )
        except Exception:
            logger.exception("Failed to change Wayland keyboard interactivity")
            return False

    def set_screen(self, screen_name: str | None) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        try:
            screen_bytes = screen_name.encode("utf-8") if screen_name else None
            return bool(self._lib.cw2_layer_shell_set_screen(pointer, screen_bytes))
        except Exception:
            logger.exception("Failed to change Wayland layer-shell screen")
            return False

    def set_activate_on_show(self, activate: bool) -> bool:
        pointer = self._pointer()
        if pointer is None:
            return False
        try:
            return bool(self._lib.cw2_layer_shell_set_activate_on_show(pointer, 1 if activate else 0))
        except Exception:
            logger.exception("Failed to change Wayland layer-shell activation policy")
            return False
