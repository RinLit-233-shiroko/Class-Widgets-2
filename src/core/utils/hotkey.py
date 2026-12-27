from __future__ import annotations

import os
import platform
from collections.abc import Callable
from contextlib import suppress

from loguru import logger
from PySide6.QtCore import (
    QObject,
    Qt,
    QTimer,
    Signal,
    Slot,
)

_MODIFIER_CANONICAL = {
    "CTRL": "CTRL",
    "CONTROL": "CTRL",
    "ALT": "ALT",
    "SHIFT": "SHIFT",
    "WIN": "WIN",
    "META": "WIN",
    "SUPER": "WIN",
    "CMD": "WIN",
    "COMMAND": "WIN",
}

# pynput 的快捷键写法（GlobalHotKeys 使用）
_PYNPUT_MODIFIERS = {
    "CTRL": "<ctrl>",
    "ALT": "<alt>",
    "SHIFT": "<shift>",
    "WIN": "<cmd>",
}

_PYNPUT_SPECIAL_KEYS = {
    "ESC": "<esc>",
    "ESCAPE": "<esc>",
    "TAB": "<tab>",
    "BACKSPACE": "<backspace>",
    "ENTER": "<enter>",
    "RETURN": "<enter>",
    "SPACE": "<space>",
    "PAUSE": "<pause>",
    "CAPSLOCK": "<caps_lock>",
    "PAGEUP": "<page_up>",
    "PAGEDOWN": "<page_down>",
    "END": "<end>",
    "HOME": "<home>",
    "LEFT": "<left>",
    "UP": "<up>",
    "RIGHT": "<right>",
    "DOWN": "<down>",
    "PRINTSCREEN": "<print_screen>",
    "PRTSC": "<print_screen>",
    "INSERT": "<insert>",
    "INS": "<insert>",
    "DELETE": "<delete>",
    "DEL": "<delete>",
    "NUMLOCK": "<num_lock>",
    "SCROLLLOCK": "<scroll_lock>",
}

_PYNPUT_CHAR_ALIASES = {
    "PLUS": "+",
    "MINUS": "-",
}

# 允许出现在快捷键字符串里的按键名
_KEY_TOKENS: set[str] = {
    "ESC",
    "ESCAPE",
    "TAB",
    "BACKSPACE",
    "ENTER",
    "RETURN",
    "SPACE",
    "PAUSE",
    "CAPSLOCK",
    "PAGEUP",
    "PAGEDOWN",
    "END",
    "HOME",
    "LEFT",
    "UP",
    "RIGHT",
    "DOWN",
    "PRINTSCREEN",
    "PRTSC",
    "INSERT",
    "INS",
    "DELETE",
    "DEL",
    "NUMLOCK",
    "SCROLLLOCK",
    ";",
    ":",
    "=",
    "+",
    "PLUS",
    ",",
    "-",
    "MINUS",
    ".",
    "/",
    "`",
    "~",
    "[",
    "{",
    "\\",
    "|",
    "]",
    "}",
    "'",
    '"',
    *"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
    *(f"F{i}" for i in range(1, 25)),
}

# Qt::Key 特殊键值（Qt 内稳定不变；避免依赖不同 PySide6 版本的枚举接口）
_QT_SPECIAL_KEYS: dict[int, str] = {
    0x01000000: "Esc",
    0x01000001: "Tab",
    0x01000003: "Backspace",
    0x01000004: "Enter",
    0x01000005: "Enter",
    0x01000006: "Insert",
    0x01000007: "Delete",
    0x01000008: "Pause",
    0x01000009: "PrintScreen",
    0x01000010: "Home",
    0x01000011: "End",
    0x01000012: "Left",
    0x01000013: "Up",
    0x01000014: "Right",
    0x01000015: "Down",
    0x01000016: "PageUp",
    0x01000017: "PageDown",
    0x01000024: "CapsLock",
    0x01000025: "NumLock",
    0x01000026: "ScrollLock",
}
for _i in range(24):
    _QT_SPECIAL_KEYS[0x01000030 + _i] = f"F{_i + 1}"

def _qt_modifier_names(modifiers: int, macos: bool | None = None) -> list[str]:
    """Qt 修饰位 → 可持久化名称。

    macOS 上 Qt 会把 Command 映射为 ControlModifier、Control 映射为 MetaModifier
    （除非设置 AA_MacDontSwapCtrlAndMeta），所以这里需要按平台换名，否则
    录制到的 ⌘ 会被 pynput 注册成物理 Control 键。
    """
    if macos is None:
        macos = platform.system() == "Darwin"
    bits = (
        (
            (0x04000000, "Cmd"),
            (0x08000000, "Alt"),
            (0x02000000, "Shift"),
            (0x10000000, "Ctrl"),
        )
        if macos
        else (
            (0x04000000, "Ctrl"),
            (0x08000000, "Alt"),
            (0x02000000, "Shift"),
            (0x10000000, "Win"),
        )
    )
    return [name for bit, name in bits if int(modifiers) & bit]

_SHIFTED_TO_BASE = {
    "!": "1",
    "@": "2",
    "#": "3",
    "$": "4",
    "%": "5",
    "^": "6",
    "&": "7",
    "*": "8",
    "(": "9",
    ")": "0",
    "_": "-",
    "+": "=",
    "{": "[",
    "}": "]",
    "|": "\\",
    ":": ";",
    '"': "'",
    "<": ",",
    ">": ".",
    "?": "/",
    "~": "`",
}


def _qt_key_name(key: int) -> str:
    """把 Qt::Key 转为规范化的按键名；修饰键或未知键返回空串。"""
    if key in _QT_SPECIAL_KEYS:
        return _QT_SPECIAL_KEYS[key]
    if 0x01 <= key <= 0x1A:
        # 某些平台按下 Ctrl 组合键时 key() 返回控制字符
        return chr(ord("A") + key - 1)
    if 0x20 <= key <= 0x7E:
        char = chr(key)
        if char.isalnum():
            return char.upper()
        return _SHIFTED_TO_BASE.get(char, char)
    return ""


def format_hotkey(key: int, modifiers: int) -> str:
    """把 QML 按键事件转换为可持久化的快捷键字符串（如 ``Ctrl+Alt+K``、``F9``）。"""
    key_name = _qt_key_name(int(key))
    if not key_name:
        return ""

    tokens = _qt_modifier_names(modifiers)
    # 不允许无修饰键的普通字符抢占全局按键
    is_function_key = key_name.startswith("F") and key_name[1:].isdigit()
    if not tokens and not is_function_key:
        return ""
    if is_function_key and int(key_name[1:]) > 20:
        # pynput 的 Key 枚举只支持到 F20
        return ""
    tokens.append(key_name)
    return "+".join(tokens)


def _split_hotkey(text: str) -> tuple[list[str], str] | None:
    """拆分为 ``(规范化修饰键列表, 按键名)``；无效时返回 None。"""
    if not text:
        return None

    normalized = text.strip()
    if not normalized:
        return None
    if normalized.endswith("++"):
        parts = [*normalized[:-2].split("+"), "+"]
    else:
        parts = normalized.split("+")

    modifiers: list[str] = []
    key_token: str | None = None
    for raw in parts:
        token = raw.strip().upper()
        if not token:
            return None
        if token in _MODIFIER_CANONICAL:
            canonical = _MODIFIER_CANONICAL[token]
            if canonical not in modifiers:
                modifiers.append(canonical)
        elif key_token is None:
            key_token = token
        else:
            return None

    if key_token is None or key_token not in _KEY_TOKENS:
        return None
    is_function_key = (
        key_token.startswith("F")
        and key_token[1:].isdigit()
        and 1 <= int(key_token[1:]) <= 24
    )
    if not modifiers and not is_function_key:
        # 裸按键（非功能键）会产生全局输入拦截，直接拒绝
        return None
    return modifiers, key_token


def _to_pynput_hotkey(text: str) -> str | None:
    """把 ``Ctrl+Alt+K`` 这类快捷键转换为 pynput GlobalHotKeys 的写法。"""
    parsed = _split_hotkey(text)
    if parsed is None:
        return None
    modifier_names, key_token = parsed
    tokens = [
        _PYNPUT_MODIFIERS[name]
        for name in modifier_names
        if name in _PYNPUT_MODIFIERS
    ]

    if key_token in _PYNPUT_SPECIAL_KEYS:
        key_part = _PYNPUT_SPECIAL_KEYS[key_token]
    elif key_token.startswith("F") and key_token[1:].isdigit():
        # pynput 的 Key 枚举只提供到 F20
        number = int(key_token[1:])
        if not 1 <= number <= 20:
            return None
        key_part = f"<f{number}>"
    else:
        token = _PYNPUT_CHAR_ALIASES.get(key_token, key_token)
        base = _SHIFTED_TO_BASE.get(token, token)
        if len(base) != 1 or base == "+":
            return None
        if token in _SHIFTED_TO_BASE and "SHIFT" not in modifier_names:
            tokens.append("<shift>")
        key_part = base.lower() if base.isalnum() else base

    tokens.append(key_part)
    return "+".join(tokens)


def _is_wayland_session() -> bool:
    """pynput 在原生 Wayland 下无法捕获全局按键；XWayland（xcb）下可正常使用。"""
    if platform.system() != "Linux":
        return False
    try:
        from PySide6.QtGui import QGuiApplication

        platform_name = QGuiApplication.platformName().strip().lower()
    except Exception:
        platform_name = ""
    if platform_name:
        return platform_name == "wayland"
    # Pre-Qt fallback: honour an explicit xcb override, otherwise use session indicators.
    qpa = os.environ.get("QT_QPA_PLATFORM", "").split(";", 1)[0].split(":", 1)[0]
    if qpa.strip().lower() == "xcb":
        return False
    if os.environ.get("WAYLAND_DISPLAY"):
        return True
    return os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"


class _PynputBridge(QObject):
    """pynput 监听线程 → Qt 主线程 的回调桥。"""

    activated = Signal()

    def __init__(self, callback: Callable[[], None], parent: QObject | None = None):
        super().__init__(parent)
        self._callback = callback
        self.activated.connect(self._dispatch, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def _dispatch(self) -> None:
        try:
            self._callback()
        except Exception:
            logger.exception("Global hotkey callback failed")


class GlobalHotkeyManager(QObject):
    """注册系统级热键（脱焦可用），各平台统一通过 pynput 监听。"""

    statusChanged = Signal(str)  # "" 表示正常，其余为错误码

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._pynput_bridge = None
        self._pynput_listener = None
        self._registered = False
        self._last_error = ""

    @property
    def registered(self) -> bool:
        return self._registered

    @property
    def last_error(self) -> str:
        return self._last_error

    def _set_error(self, code: str) -> None:
        if self._last_error == code:
            return
        self._last_error = code
        self.statusChanged.emit(code)

    def register(self, hotkey: str, callback: Callable[[], None]) -> bool:
        self.unregister()
        spec = _to_pynput_hotkey(hotkey)
        if spec is None:
            logger.warning("Invalid global hotkey: {}", hotkey)
            self._set_error("invalid_hotkey")
            return False

        if _is_wayland_session():
            logger.warning(
                "Wayland does not support global hotkeys via pynput; skipping {}",
                hotkey,
            )
            self._set_error("wayland")
            return False

        try:
            from pynput import keyboard
        except Exception:
            hint = {
                "Linux": "需要 X11 环境与 python-xlib",
                "Darwin": "请安装 pynput（需要授予辅助功能/输入监控权限）",
            }.get(platform.system(), "请安装 pynput")
            logger.warning(
                "pynput is required for global hotkeys on {} ({})；skipping {}",
                platform.system(),
                hint,
                hotkey,
            )
            self._set_error("missing_dependency")
            return False

        bridge = _PynputBridge(callback, self)
        try:
            listener = keyboard.GlobalHotKeys({spec: bridge.activated.emit})
            listener.daemon = True
            listener.start()
        except Exception:
            logger.exception("Failed to register global hotkey {}", hotkey)
            with suppress(Exception):
                bridge.deleteLater()
            self._set_error("register_failed")
            return False

        self._pynput_listener = listener
        self._pynput_bridge = bridge
        self._registered = True
        self._set_error("")
        QTimer.singleShot(250, lambda: self._verify_pynput_listener(listener))
        if platform.system() == "Darwin":
            logger.info(
                "Registered global hotkey: {} (pynput: {}; macOS 需要在系统设置中授予辅助功能/输入监控权限)",
                hotkey,
                spec,
            )
        else:
            logger.info("Registered global hotkey: {} (pynput: {})", hotkey, spec)
        return True

    def _verify_pynput_listener(self, listener) -> None:
        """监听线程若在启动后立即退出（权限/显示服务异常），及时撤销注册状态。"""
        if self._pynput_listener is not listener:
            return
        is_alive = getattr(listener, "is_alive", None)
        if callable(is_alive) and not is_alive():
            logger.warning(
                "Global hotkey listener stopped unexpectedly on {}; the shortcut may not work",
                platform.system(),
            )
            self._registered = False
            self._pynput_listener = None
            bridge, self._pynput_bridge = self._pynput_bridge, None
            if bridge is not None:
                with suppress(Exception):
                    bridge.deleteLater()
            self._set_error("listener_stopped")

    def unregister(self) -> None:
        self._set_error("")
        if not self._registered:
            return
        self._registered = False

        listener, self._pynput_listener = self._pynput_listener, None
        if listener is not None:
            with suppress(Exception):
                listener.stop()
            with suppress(Exception):
                listener.join(0.5)

        bridge, self._pynput_bridge = self._pynput_bridge, None
        if bridge is not None:
            with suppress(Exception):
                bridge.deleteLater()
