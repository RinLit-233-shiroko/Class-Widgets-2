from __future__ import annotations

import platform
from collections.abc import Callable
from typing import TYPE_CHECKING

from loguru import logger
from PySide6.QtCore import Property, QObject, QPoint, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from src.core.config.model import WakeTrigger
from src.core.utils.hotkey import GlobalHotkeyManager, format_hotkey

if TYPE_CHECKING:
    from src.core.config.manager import ConfigManager


class WakeController(QObject):
    """管理全部隐藏快捷切换、临时唤醒状态机与全局热键生命周期。"""

    WAKE_EXIT_ANIMATION_MS = 260

    activeChanged = Signal()
    closingChanged = Signal()
    fullyHideChanged = Signal(bool)
    hotkeyErrorChanged = Signal()
    panelRequested = Signal(QPoint)

    def __init__(
        self,
        configs: ConfigManager,
        widgets_window_provider: Callable[[], object | None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.configs = configs
        self._widgets_window_provider = widgets_window_provider
        self._active = False
        self._closing = False
        self._recording = False
        self._last_fully_hide = bool(self.configs.interactions.fully_hide)
        self._hotkey_spec: str | None = None
        self._hotkey_error = ""
        self._hotkey_manager = GlobalHotkeyManager(self)
        self._hotkey_manager.statusChanged.connect(self._on_hotkey_status_changed)
        self.configs.configChanged.connect(self._on_config_changed)

    @Property(bool, notify=activeChanged)
    def active(self) -> bool:
        """当前是否处于临时唤醒状态（仅运行时，不写入配置）。"""
        return self._active

    @Property(bool, notify=closingChanged)
    def closing(self) -> bool:
        """唤醒退出动画进行中。"""
        return self._closing

    @Property(str, notify=hotkeyErrorChanged)
    def hotkeyError(self) -> str:
        """全局热键注册失败的错误码（空串表示正常或未启用）。"""
        return self._hotkey_error

    @Property(bool, constant=True)
    def needsPermissionShortcut(self) -> bool:
        """当前平台是否适合提供系统辅助功能/快捷键授权跳转。"""
        return platform.system() == "Darwin"

    def _on_hotkey_status_changed(self, code: str) -> None:
        if code and code != self._hotkey_error:
            # 监听线程启动失败或异常退出时清掉缓存，允许后续重试
            self._hotkey_spec = None
        if self._hotkey_error == code:
            return
        self._hotkey_error = code
        self.hotkeyErrorChanged.emit()

    def _trigger_allows(self, source: str) -> bool:
        wake = self.configs.interactions.wake
        if not wake.enabled:
            return False
        trigger = getattr(wake.trigger, "value", wake.trigger)
        return trigger in (source, WakeTrigger.BOTH.value)

    def _applicable(self) -> bool:
        layer = self.configs.preferences.widgets_layer
        layer_value = getattr(layer, "value", layer)
        return layer_value == "bottom" or bool(self.configs.interactions.fully_hide)

    @Slot()
    def toggle(self) -> None:
        if self._active:
            self.exit()
        else:
            self.enter()

    @Slot()
    def enter(self) -> None:
        if self._active:
            return
        if not self.configs.interactions.wake.enabled or not self._applicable():
            return
        self._active = True
        self.activeChanged.emit()
        logger.debug("Wake mode entered")

    @Slot()
    def exit(self) -> None:
        if not self._active or self._closing:
            return
        self._closing = True
        self.closingChanged.emit()
        QTimer.singleShot(self.WAKE_EXIT_ANIMATION_MS, self._finish_exit)

    def _finish_exit(self) -> None:
        if not self._closing:
            return
        self._closing = False
        self._active = False
        self.closingChanged.emit()
        self.activeChanged.emit()
        logger.debug("Wake mode exited")

    def on_tray_left_clicked(self, pos: QPoint) -> None:
        if self._active:
            self.exit()
            return
        if self._trigger_allows("tray_click") and self._applicable():
            self.enter()
        else:
            self.panelRequested.emit(pos)

    @Slot()
    def handleHotkey(self) -> None:
        if self._recording:
            return
        if self._active:
            self.exit()
            return
        if self._trigger_allows("hotkey") and self._applicable():
            self.enter()

    @Slot(bool)
    def setRecording(self, recording: bool) -> None:
        recording = bool(recording)
        if self._recording == recording:
            return
        self._recording = recording
        if recording:
            # 录制期间暂停全局监听，避免按到当前已绑定按键时误触发唤醒
            self._hotkey_spec = None
            self._hotkey_manager.unregister()
        else:
            self.sync_hotkey()

    @Slot(int, int, result=str)
    def formatHotkey(self, key: int, modifiers: int) -> str:
        return format_hotkey(key, modifiers)

    @Slot(int, int, result=bool)
    def isPointOverWidget(self, x: int, y: int) -> bool:
        if self._widgets_window_provider is None:
            return False
        window = self._widgets_window_provider()
        if window is None:
            return False
        return window.is_point_over_widget(x, y)

    @Slot(result=bool)
    def toggleFullyHide(self) -> bool:
        key = "interactions.fully_hide"
        if self.configs.isKeyLocked(key):
            logger.warning("Attempt to modify locked config key: {}. Blocked.", key)
            return False
        self.configs.interactions.fully_hide = not self.configs.interactions.fully_hide
        return True

    def sync_hotkey(self) -> None:
        if self._recording:
            return
        wake = self.configs.interactions.wake
        trigger = getattr(wake.trigger, "value", wake.trigger)
        enabled = bool(wake.enabled) and trigger in (
            WakeTrigger.HOTKEY.value,
            WakeTrigger.BOTH.value,
        )
        spec = str(wake.hotkey) if enabled else None
        if spec == self._hotkey_spec:
            return
        if spec is None:
            self._hotkey_spec = None
            self._hotkey_manager.unregister()
            return
        ok = self._hotkey_manager.register(spec, self.handleHotkey)
        # 注册失败时保留 None，允许下次配置变化或重新保存时自动重试
        self._hotkey_spec = spec if ok else None

    def _on_config_changed(self) -> None:
        self.sync_hotkey()
        fully_hide = bool(self.configs.interactions.fully_hide)
        if fully_hide != self._last_fully_hide:
            self._last_fully_hide = fully_hide
            self.fullyHideChanged.emit(fully_hide)
        if self._active and (
            not self.configs.interactions.wake.enabled or not self._applicable()
        ):
            self.exit()

    @Slot(result=bool)
    def openPermissionSettings(self) -> bool:
        system = platform.system()
        if system == "Darwin":
            return QDesktopServices.openUrl(
                QUrl(
                    "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
                )
            )
        if system == "Windows":
            return QDesktopServices.openUrl(QUrl("ms-settings:keyboard"))
        return False

    def cleanup(self) -> None:
        self._hotkey_spec = None
        self._hotkey_manager.unregister()
