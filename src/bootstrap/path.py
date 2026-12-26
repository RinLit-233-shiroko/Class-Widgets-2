"""路径解析模块"""
# 从 src.core.storage.directories 拆出来的，那边只保留 QML 的导出
# 主要是为了防止循环引用，要用路径的模块很有可能（如 X11 兼容）被 central 导入。

import os
import sys
from pathlib import Path

from platformdirs import user_data_path
from src import __version__

from .work_path import LEGACY_WORK_LAYOUT_VERSION, resolve_work_path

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


INSTALL_PATH = _installation_path()
PORTABLE_PATH = INSTALL_PATH / "PORTABLE"
USER_WORK_PATH = Path(user_data_path("Class_Widgets_2", appauthor=False, roaming=False))
PORTABLE_WORK_PATH = INSTALL_PATH / "data"
USE_LEGACY_WORK_LAYOUT = __version__ == LEGACY_WORK_LAYOUT_VERSION
_WORK_PATH_OVERRIDE = os.environ.get("CW_WORK_PATH", "").strip()
WORK_PATH_OVERRIDDEN = bool(_WORK_PATH_OVERRIDE)
WORK_PATH = resolve_work_path(
    resource_path=RESOURCE_PATH,
    install_path=INSTALL_PATH,
    user_work_path=USER_WORK_PATH,
    version=__version__,
)

CONFIGS_PATH = WORK_PATH / "configs"
SCHEDULES_PATH = CONFIGS_PATH / "schedules"
THEMES_PATH = WORK_PATH / "themes"
PLUGINS_PATH = WORK_PATH / "plugins"
CACHE_PATH = WORK_PATH / "cache"
PLUGIN_CACHE_PATH = CACHE_PATH / "plugin-cache"
TEMP_PATH = WORK_PATH / "temp"
CUSTOM_AUDIO_PATH = WORK_PATH / "audio"
BUILTIN_PLUGINS_PATH = SRC_PATH / "plugins"
LOGS_PATH = WORK_PATH / "logs"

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
