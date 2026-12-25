import ctypes
import platform
import threading
from pathlib import Path

from jeepney import DBusAddress, new_method_call
from jeepney.io.blocking import open_dbus_connection
from jeepney.wrappers import unwrap_msg
from loguru import logger
from PySide6.QtCore import QObject, QPoint, Signal
from PySide6.QtGui import QCursor, QIcon
from PySide6.QtWidgets import QSystemTrayIcon

from src.core import ASSETS_PATH

APP_NAME = "Class Widgets 2"
APP_DESKTOP_ID = "cn.rinlit.classwidgets"
APP_ICON_PATH = Path(ASSETS_PATH / "images" / "logo.png").as_posix()

_NOTIFICATION_ADDRESS = DBusAddress(
    "/org/freedesktop/Notifications",
    bus_name="org.freedesktop.Notifications",
    interface="org.freedesktop.Notifications",
)
_REPLY_TIMEOUT_S = 1.0
# Reuse one connection for the process lifetime: GNOME associates a
# notification source with the sender's D-Bus connection and discards its
# notifications when that connection vanishes.
_dbus_lock = threading.Lock()
_dbus_connection = None


def _close_dbus_connection() -> None:
    global _dbus_connection
    if _dbus_connection is not None:
        try:
            _dbus_connection.close()
        except Exception:
            pass
        _dbus_connection = None


def _get_dbus_connection():
    global _dbus_connection
    if _dbus_connection is None:
        _dbus_connection = open_dbus_connection()
    return _dbus_connection

# 我真受不了了，自己接 DBus 的来（
def send_linux_notification(
    title: str,
    text: str,
    icon_path: str,
    timeout_ms: int,
) -> bool:
    """Send a notification directly through the freedesktop D-Bus service.

    QSystemTrayIcon.showMessage() sends notifications with the "low" urgency
    hint on Linux, which makes GNOME Shell silently collect them in the
    notification center instead of showing a banner. Calling the D-Bus service
    directly lets us use normal urgency so the banner is displayed.
    """
    if platform.system() != "Linux":
        return False

    notification_icon = Path(icon_path).as_posix() if icon_path else ""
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

    message = new_method_call(
        _NOTIFICATION_ADDRESS,
        "Notify",
        "susssasa{sv}i",
        (
            APP_NAME,
            0,
            app_icon,
            str(title).replace("\x00", ""),
            str(text or "").replace("\x00", ""),
            [],
            hints,
            max(0, min(int(timeout_ms), 2**31 - 1)),
        ),
    )

    try:
        with _dbus_lock:
            connection = _get_dbus_connection()
            try:
                reply = connection.send_and_get_reply(message, timeout=_REPLY_TIMEOUT_S)
                unwrap_msg(reply)
            except Exception:
                # Drop the connection so the next notification starts cleanly.
                _close_dbus_connection()
                raise
        return True
    except Exception as error:
        logger.debug("Failed to send Linux notification: {}", error)
        return False


class TrayIcon(QObject):
    togglePanel = Signal(QPoint)
    leftClicked = Signal(QPoint)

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

    def _show_message(
        self,
        title: str,
        text: str,
        icon_path: str,
        timeout: int,
        icon: QIcon = None,
    ):
        if send_linux_notification(title, text, icon_path, timeout):
            return
        self.tray.showMessage(
            title,
            text,
            icon or QIcon(Path(icon_path).as_posix()),
            timeout,
        )

    def push_update_notification(self, title: str, text: str):
        self._show_message(title, text, self.icon_paths["update_available"], 10000)

    def push_up_to_date_notification(self, title: str, text: str):
        self._show_message(title, text, self.icon_paths["up_to_date"], 10000)

    def push_error_notification(self, title: str, text: str):
        self._show_message(title, text, self.icon_paths["error"], 5000)

    def push_notification(self, title: str, text: str, icon: QIcon = None):
        self._show_message(title, text, self.icon_paths["default"], 5000, icon)

    def cleanup(self):
        self.tray.hide()
        self.tray.deleteLater()

