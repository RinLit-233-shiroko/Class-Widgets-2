# 实际逻辑拆到 bootstrap 里了，为了防止 central 循环引用。

from PySide6.QtCore import QObject, Slot

from src.bootstrap.path import (
    APP_DIR_NAME,
    ASSETS_PATH,
    BUILTIN_PLUGINS_PATH,
    CACHE_PATH,
    CONFIGS_PATH,
    CUSTOM_AUDIO_PATH,
    CW_PATH,
    DATA_PATH,
    DEFAULT_THEME,
    EXAMPLES_PATH,
    INSTALL_PATH,
    LOGS_PATH,
    PATHS,
    PLUGIN_CACHE_PATH,
    PLUGINS_PATH,
    PORTABLE_PATH,
    PORTABLE_WORK_PATH,
    QML_PATH,
    RESOURCE_PATH,
    ROOT_PATH,
    SCHEDULES_PATH,
    SRC_PATH,
    STATE_PATH,
    TEMP_PATH,
    THEMES_PATH,
    USE_LEGACY_WORK_LAYOUT,
    USE_PORTABLE_LAYOUT,
    USE_XDG_LAYOUT,
    USER_WORK_PATH,
    WORK_PATH,
    WORK_PATH_OVERRIDDEN,
)


class PathManager(QObject):
    def __init__(self):
        super().__init__()

    @Slot(str, result=str)
    def root(self, path_name: str) -> str:
        return ROOT_PATH.joinpath(path_name).resolve().as_uri()

    @Slot(str, result=str)
    def assets(self, path_name: str) -> str:
        return ASSETS_PATH.joinpath(path_name).resolve().as_uri()

    @Slot(str, result=str)
    def qml(self, path_name: str) -> str:
        return CW_PATH.joinpath(path_name).resolve().as_uri()

    @Slot(str, result=str)
    def images(self, path_name: str) -> str:
        return ASSETS_PATH.joinpath("images", path_name).resolve().as_uri()


if __name__ == "__main__":
    for path in PATHS:
        print(path)
