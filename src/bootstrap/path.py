"""路径解析模块"""
# 从 src.core.storage.directories 拆出来的，那边只保留 QML 的导出
# 主要是为了防止循环引用，要用路径的模块很有可能（如 X11 兼容）被 central 导入。

import os
import sys
from pathlib import Path

from platformdirs import user_data_path
from src import __version__

APP_DIR_NAME = "Class_Widgets_2"
LEGACY_WORK_LAYOUT_VERSION = "2.0.0.dev31546377"

# Resource paths remain inside the application, even when it is installed read-only.
RESOURCE_PATH = Path(getattr(sys, "_MEIPASS", Path(__file__).parents[2])).resolve()
ROOT_PATH = RESOURCE_PATH
SRC_PATH = RESOURCE_PATH / "src"

ASSETS_PATH = RESOURCE_PATH / "assets"
QML_PATH = SRC_PATH / "qml"
CW_PATH = QML_PATH / "ClassWidgets"
DEFAULT_THEME = QML_PATH


def _installation_path() -> Path:
    if not getattr(sys, "frozen", False):
        return RESOURCE_PATH

    executable = Path(sys.executable).resolve()
    # macOS app resources live *inside* the bundle; portable data lives beside it.
    if (
        executable.parent.name == "MacOS"
        and executable.parent.parent.name == "Contents"
        and executable.parent.parent.parent.suffix == ".app"
    ):
        return executable.parent.parent.parent.parent
    return executable.parent


def _xdg_base(env_name: str, default: Path) -> Path:
    """Resolve an XDG base directory, ignoring empty or relative overrides."""
    value = os.environ.get(env_name, "").strip()
    if value:
        candidate = Path(value)
        if candidate.is_absolute():
            return candidate
    return default


def _xdg_runtime_base() -> Path | None:
    value = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if value:
        candidate = Path(value)
        if candidate.is_absolute():
            return candidate
    return None


INSTALL_PATH = _installation_path()
PORTABLE_PATH = INSTALL_PATH / "PORTABLE"
PORTABLE_WORK_PATH = INSTALL_PATH / "data"
USE_LEGACY_WORK_LAYOUT = __version__ == LEGACY_WORK_LAYOUT_VERSION

_IS_XDG_PLATFORM = sys.platform not in ("win32", "darwin")
if _IS_XDG_PLATFORM:
    _XDG_CONFIG_HOME = _xdg_base("XDG_CONFIG_HOME", Path.home() / ".config")
    _XDG_DATA_HOME = _xdg_base("XDG_DATA_HOME", Path.home() / ".local" / "share")
    _XDG_CACHE_HOME = _xdg_base("XDG_CACHE_HOME", Path.home() / ".cache")
    _XDG_STATE_HOME = _xdg_base("XDG_STATE_HOME", Path.home() / ".local" / "state")
    _XDG_RUNTIME_DIR = _xdg_runtime_base()
    USER_WORK_PATH = _XDG_DATA_HOME / APP_DIR_NAME
else:
    _XDG_CONFIG_HOME = None
    _XDG_DATA_HOME = None
    _XDG_CACHE_HOME = None
    _XDG_STATE_HOME = None
    _XDG_RUNTIME_DIR = None
    USER_WORK_PATH = Path(
        user_data_path(APP_DIR_NAME, appauthor=False, roaming=False)
    )

_WORK_PATH_OVERRIDE = os.environ.get("CW_WORK_PATH", "").strip()
WORK_PATH_OVERRIDDEN = bool(_WORK_PATH_OVERRIDE)
USE_PORTABLE_LAYOUT = (
    not WORK_PATH_OVERRIDDEN
    and not USE_LEGACY_WORK_LAYOUT
    and PORTABLE_PATH.is_file()
)
USE_XDG_LAYOUT = (
    _IS_XDG_PLATFORM
    and not WORK_PATH_OVERRIDDEN
    and not USE_LEGACY_WORK_LAYOUT
    and not USE_PORTABLE_LAYOUT
)
WORK_PATH = (
    Path(_WORK_PATH_OVERRIDE).expanduser().absolute() if WORK_PATH_OVERRIDDEN
    else INSTALL_PATH if USE_LEGACY_WORK_LAYOUT
    else PORTABLE_WORK_PATH if USE_PORTABLE_LAYOUT
    else USER_WORK_PATH
)

if USE_XDG_LAYOUT:
    # Follow the XDG Base Directory Specification on Linux/BSD. Application
    # resources stay below their respective base directories instead of
    # sharing one writable workspace.
    CONFIGS_PATH = _XDG_CONFIG_HOME / APP_DIR_NAME
    SCHEDULES_PATH = CONFIGS_PATH / "schedules"
    DATA_PATH = _XDG_DATA_HOME / APP_DIR_NAME
    THEMES_PATH = DATA_PATH / "themes"
    PLUGINS_PATH = DATA_PATH / "plugins"
    CUSTOM_AUDIO_PATH = DATA_PATH / "audio"
    CACHE_PATH = _XDG_CACHE_HOME / APP_DIR_NAME
    PLUGIN_CACHE_PATH = CACHE_PATH / "plugin-cache"
    STATE_PATH = _XDG_STATE_HOME / APP_DIR_NAME
    LOGS_PATH = STATE_PATH / "logs"
    TEMP_PATH = (
        _XDG_RUNTIME_DIR / APP_DIR_NAME
        if _XDG_RUNTIME_DIR is not None
        else CACHE_PATH / "temp"
    )
else:
    CONFIGS_PATH = WORK_PATH / "configs"
    SCHEDULES_PATH = CONFIGS_PATH / "schedules"
    DATA_PATH = WORK_PATH
    THEMES_PATH = WORK_PATH / "themes"
    PLUGINS_PATH = WORK_PATH / "plugins"
    CACHE_PATH = WORK_PATH / "cache"
    PLUGIN_CACHE_PATH = CACHE_PATH / "plugin-cache"
    TEMP_PATH = WORK_PATH / "temp"
    CUSTOM_AUDIO_PATH = WORK_PATH / "audio"
    LOGS_PATH = WORK_PATH / "logs"
    STATE_PATH = WORK_PATH

BUILTIN_PLUGINS_PATH = SRC_PATH / "plugins"

EXAMPLES_PATH = RESOURCE_PATH / "examples"

PATHS = [
    SRC_PATH,
    ASSETS_PATH,
    QML_PATH,
    THEMES_PATH,
    PLUGINS_PATH,
    BUILTIN_PLUGINS_PATH,
    EXAMPLES_PATH,
]


if __name__ == "__main__":
    for path in PATHS:
        print(path)
