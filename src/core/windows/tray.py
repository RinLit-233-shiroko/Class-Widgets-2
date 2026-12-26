import ctypes
import os
import platform
import queue
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from loguru import logger
from PySide6.QtCore import QObject, QPoint, Qt, Signal, Slot
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import QSystemTrayIcon

from src.core import ASSETS_PATH
from src.core.storage.directories import TEMP_PATH

APP_NAME = "Class Widgets 2"
APP_DESKTOP_ID = "cn.rinlit.classwidgets"
APP_ICON_PATH = Path(ASSETS_PATH / "images" / "logo.png").as_posix()
_REPLY_TIMEOUT_S = 1.0
_WORKER_JOIN_TIMEOUT_S = 0.2
_IS_LINUX = sys.platform.startswith("linux")
_LINUX_ICON_CACHE_DIR = TEMP_PATH / "notification-icons"


@dataclass(frozen=True)
class _LinuxNotification:
    title: str
    text: str
    icon_path: str
    timeout_ms: int
    icon: QIcon | None = None


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _prune_stale_linux_icon_cache() -> None:
    """Remove cached icons left behind by notification workers that are no longer running."""
    try:
        if not _LINUX_ICON_CACHE_DIR.is_dir():
            return
        current_pid = os.getpid()
        for path in _LINUX_ICON_CACHE_DIR.glob("custom-*.png"):
            if not path.is_file():
                continue
            try:
                pid = int(path.name[len("custom-"):].split("-", 1)[0])
            except (IndexError, ValueError):
                continue
            if pid == current_pid or _pid_exists(pid):
                continue
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as error:
                logger.debug("Failed to remove stale notification icon {}: {}", path, error)
        try:
            _LINUX_ICON_CACHE_DIR.rmdir()
        except OSError:
            pass
    except Exception as error:
        logger.debug("Failed to prune stale notification icon cache: {}", error)


def _resolve_linux_icon_path(
    icon_path: str,
    icon: QIcon | None,
    cached_paths: set[Path] | None = None,
) -> str:
    if icon is None:
        return icon_path
    target: Path | None = None
    try:
        _LINUX_ICON_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        target = _LINUX_ICON_CACHE_DIR / f"custom-{os.getpid()}-{icon.cacheKey():x}.png"
        pixmap = icon.pixmap(64, 64)
        if pixmap.isNull() or not pixmap.save(target.as_posix(), "PNG"):
            raise OSError("failed to save custom notification icon")
        if cached_paths is not None:
            cached_paths.add(target)
        return target.as_posix()
    except Exception as error:
        if target is not None:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        logger.debug("Failed to cache Linux notification icon: {}", error)
        return icon_path


class _LinuxNotificationWorker:
    """Send notifications through a persistent D-Bus connection off the UI thread."""

    def __init__(self, on_failure):
        self._on_failure = on_failure
        self._queue: queue.Queue[_LinuxNotification | None] = queue.Queue()
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._connection = None

    def submit(self, request: _LinuxNotification) -> bool:
        with self._state_lock:
            if self._stop_event.is_set():
                return False
            if self._thread is None or not self._thread.is_alive():
                thread = threading.Thread(
                    target=self._run,
                    name="linux-notifications",
                    daemon=True,
                )
                try:
                    thread.start()
                except Exception as error:
                    logger.error("Failed to start Linux notification worker: {}", error)
                    self._thread = None
                    return False
                self._thread = thread
            # Enqueue while holding the state lock so shutdown cannot place
            # its sentinel ahead of an already accepted request.
            self._queue.put(request)
            return True

    def shutdown(self, join_timeout: float = _WORKER_JOIN_TIMEOUT_S) -> None:
        with self._state_lock:
            if not self._stop_event.is_set():
                self._stop_event.set()
                self._queue.put(None)
            thread = self._thread
        if thread is None or thread is threading.current_thread():
            return
        if join_timeout > 0 and thread.is_alive():
            thread.join(join_timeout)
        if not thread.is_alive():
            with self._state_lock:
                if self._thread is thread:
                    self._thread = None

    def _run(self) -> None:
        try:
            while not self._stop_event.is_set():
                request = self._queue.get()
                if request is None or self._stop_event.is_set():
                    break
                try:
                    success = self._send(request)
                except Exception as error:
                    # _send normally handles its own errors; this is a last
                    # resort so one malformed request cannot kill the worker.
                    self._close_connection()
                    logger.exception("Unexpected error sending Linux notification: {}", error)
                    success = False
                if not success and not self._stop_event.is_set():
                    try:
                        self._on_failure(request)
                    except Exception:
                        logger.exception("Failed to deliver notification failure callback")
        except Exception:
            logger.exception("Linux notification worker stopped unexpectedly")
        finally:
            self._close_connection()

    def _get_connection(self):
        if self._connection is None:
            from jeepney.io.blocking import open_dbus_connection

            self._connection = open_dbus_connection()
        return self._connection

    def _close_connection(self) -> None:
        connection = self._connection
        self._connection = None
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass

    def _send(self, request: _LinuxNotification) -> bool:
        try:
            from jeepney import DBusAddress, new_method_call
            from jeepney.wrappers import DBusErrorResponse, unwrap_msg

            notification_icon = Path(request.icon_path).as_posix() if request.icon_path else ""
            app_icon = APP_ICON_PATH if Path(APP_ICON_PATH).is_file() else notification_icon
            hints = {
                # Normal urgency is required for GNOME Shell to show a banner.
                "urgency": ("y", 1),
                "desktop-entry": ("s", APP_DESKTOP_ID),
            }
            if notification_icon:
                # GNOME shows the per-notification icon from image-path; app_icon is
                # mainly a fallback used by notification daemons without app metadata.
                hints["image-path"] = ("s", notification_icon)

            address = DBusAddress(
                "/org/freedesktop/Notifications",
                bus_name="org.freedesktop.Notifications",
                interface="org.freedesktop.Notifications",
            )
            message = new_method_call(
                address,
                "Notify",
                "susssasa{sv}i",
                (
                    APP_NAME,
                    0,
                    app_icon,
                    str(request.title).replace("\x00", ""),
                    str(request.text or "").replace("\x00", ""),
                    [],
                    hints,
                    max(0, min(int(request.timeout_ms), 2**31 - 1)),
                ),
            )
            connection = self._get_connection()
        except Exception as error:
            logger.debug("Failed to prepare Linux notification: {!r}", error)
            return False

        try:
            reply = connection.send_and_get_reply(message, timeout=_REPLY_TIMEOUT_S)
            unwrap_msg(reply)
            return True
        except DBusErrorResponse as error:
            # The daemon rejected the request; the connection itself is still usable.
            logger.warning("Linux notification service rejected the notification: {}", error)
            return False
        except Exception as error:
            # Drop transport-level failures so the next notification reconnects.
            self._close_connection()
            logger.debug("Failed to send Linux notification: {!r}", error)
            return False


class TrayIcon(QObject):
    togglePanel = Signal(QPoint)
    leftClicked = Signal(QPoint)
    _linuxNotificationFailed = Signal(object)

    def __init__(self):
        super().__init__()
        tray_icon_path = Path(ASSETS_PATH / "images" / "tray_icon.png").as_posix()
        icons_dir = Path(ASSETS_PATH / "images" / "icons")

        self.icon_paths = {
            "default": tray_icon_path,
            "error": Path(icons_dir / "cw2_error.png").as_posix(),
            "update_available": Path(icons_dir / "cw2_update_available.png").as_posix(),
            "up_to_date": Path(icons_dir / "cw2_up_to_date.png").as_posix(),
        }

        self._linux_notifications: _LinuxNotificationWorker | None = None
        self._linux_icon_cache: set[Path] = set()
        self._closing = False
        if _IS_LINUX:
            _prune_stale_linux_icon_cache()
            self._linuxNotificationFailed.connect(
                self._show_fallback_message,
                Qt.ConnectionType.QueuedConnection,
            )

        self._set_app_user_model_id("Class Widgets 2")

        self.tray = QSystemTrayIcon(QIcon(tray_icon_path), self)
        self.tray.setToolTip("Class Widgets 2")
        self.tray.activated.connect(self.on_click)
        self.tray.show()

    def _set_app_user_model_id(self, app_id: str):
        if platform.system() != "Windows":
            return
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except Exception as e:
            logger.error(f"Failed to set AppUserModelID: {e}")

    def on_click(self, reason):
        pos = QCursor.pos()
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.leftClicked.emit(pos)
        else:
            self.togglePanel.emit(pos)

    def _show_tray_message(
        self,
        title: str,
        text: str,
        icon_path: str,
        timeout: int,
        icon: QIcon | None = None,
    ):
        self.tray.showMessage(
            title,
            text,
            icon or QIcon(Path(icon_path).as_posix()),
            timeout,
        )

    @Slot(object)
    def _show_fallback_message(self, request: _LinuxNotification):
        if self._closing:
            return
        self._show_tray_message(
            request.title,
            request.text,
            request.icon_path,
            request.timeout_ms,
            request.icon,
        )

    def _show_message(
        self,
        title: str,
        text: str,
        icon_path: str,
        timeout: int,
        icon: QIcon = None,
    ):
        if _IS_LINUX and not self._closing:
            if self._linux_notifications is None:
                self._linux_notifications = _LinuxNotificationWorker(
                    self._linuxNotificationFailed.emit
                )
            cache_count_before = len(self._linux_icon_cache)
            dbus_icon_path = _resolve_linux_icon_path(
                icon_path, icon, self._linux_icon_cache
            )
            request = _LinuxNotification(title, text, dbus_icon_path, timeout, icon)
            if self._linux_notifications.submit(request):
                return
            if (
                len(self._linux_icon_cache) > cache_count_before
                and Path(dbus_icon_path) in self._linux_icon_cache
            ):
                self._remove_linux_icon_cache_path(Path(dbus_icon_path))
        if not self._closing:
            self._show_tray_message(title, text, icon_path, timeout, icon)

    def _remove_linux_icon_cache_path(self, path: Path) -> None:
        if path not in self._linux_icon_cache:
            return
        self._linux_icon_cache.discard(path)
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            logger.debug("Failed to remove notification icon {}: {}", path, error)
        try:
            _LINUX_ICON_CACHE_DIR.rmdir()
        except OSError:
            pass

    def _cleanup_linux_icon_cache(self) -> None:
        for path in list(self._linux_icon_cache):
            self._remove_linux_icon_cache_path(path)

    def push_update_notification(self, title: str, text: str):
        self._show_message(title, text, self.icon_paths["update_available"], 10000)

    def push_up_to_date_notification(self, title: str, text: str):
        self._show_message(title, text, self.icon_paths["up_to_date"], 10000)

    def push_error_notification(self, title: str, text: str):
        self._show_message(title, text, self.icon_paths["error"], 5000)

    def push_notification(self, title: str, text: str, icon: QIcon = None):
        self._show_message(title, text, self.icon_paths["default"], 5000, icon)

    def cleanup(self):
        self._closing = True
        if self._linux_notifications is not None:
            self._linux_notifications.shutdown()
            self._linux_notifications = None
        self._cleanup_linux_icon_cache()
        self.tray.hide()
        self.tray.deleteLater()
