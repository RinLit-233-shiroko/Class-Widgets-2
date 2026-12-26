from __future__ import annotations

from collections.abc import Callable
from enum import Enum

from loguru import logger
from pydantic import BaseModel, Extra, Field, PrivateAttr, model_validator
from PySide6.QtCore import QCoreApplication, QLocale

from src import __version__, __version_type__

from ..notification import NotificationProviderConfig

type JsonScalar = str | int | float | bool | None
type JsonData = JsonScalar | dict[str, "JsonData"] | list["JsonData"]

GITHUB_MIRRORS: dict[str, str] = {
    "gh_proxy": "https://gh-proxy.com/",
    "gitfast": "https://gitfast.top/",
}

DEFAULT_RELEASES_URL: str = "https://classwidgets.rinlit.cn/2/releases.json"
RELEASES_SERVERS: dict[str, str] = {
    "official": DEFAULT_RELEASES_URL,
    "apac": "https://cw2-apac.helloswx.top/releases.json",
    "wnam": "https://cw2.helloswx.top/releases.json",
}
DEFAULT_RELEASES_SERVER: str = "official"
CUSTOM_RELEASES_SERVER: str = "custom"
VALID_RELEASES_SERVERS: set[str] = {*RELEASES_SERVERS, CUSTOM_RELEASES_SERVER}


def _normalize_releases_url(url: str | None) -> str:
    return str(url or "").strip().rstrip("/")


BUILTIN_RELEASES_URLS: set[str] = {
    _normalize_releases_url(server_url) for server_url in RELEASES_SERVERS.values()
}


def _releases_server_for_url(url: str | None) -> str:
    normalized = _normalize_releases_url(url)
    for server, server_url in RELEASES_SERVERS.items():
        if normalized == _normalize_releases_url(server_url):
            return server
    return CUSTOM_RELEASES_SERVER if normalized else DEFAULT_RELEASES_SERVER


def _releases_url_for_server(server: str, custom_url: str = "") -> str:
    if server in RELEASES_SERVERS:
        return RELEASES_SERVERS[server]
    if server == CUSTOM_RELEASES_SERVER:
        return custom_url.strip()
    return DEFAULT_RELEASES_URL


class ConfigBaseModel(BaseModel):
    _on_change: Callable[[], None] | None = PrivateAttr(default=None)
    _config_path: str | None = PrivateAttr(default=None)
    _locked_keys: set[str] = PrivateAttr(default_factory=set)

    def __init__(self, **data):
        super().__init__(**data)
        for name, value in self.__dict__.items():
            if isinstance(value, ConfigBaseModel):
                value._on_change = self._on_change

    def _bind_context(self, value: ConfigBaseModel, path: str | None = None) -> None:
        """将当前模型的变更回调、路径和锁定配置传递给嵌套模型。"""
        value._on_change = self._on_change
        value._config_path = path
        value._locked_keys = self._locked_keys
        for field_name in type(value).model_fields:
            child = getattr(value, field_name)
            if isinstance(child, ConfigBaseModel):
                child_path = f"{path}.{field_name}" if path else field_name
                self._bind_context(child, child_path)

    def _bind_runtime_context(
        self,
        path: str | None,
        locked_keys: set[str],
        on_change: Callable[[], None] | None,
    ) -> None:
        """绑定独立运行时模型的配置路径、锁定集合和变更回调。"""
        self._config_path = path
        self._locked_keys = locked_keys
        self._on_change = on_change
        for field_name in type(self).model_fields:
            child = getattr(self, field_name)
            if isinstance(child, ConfigBaseModel):
                child_path = f"{path}.{field_name}" if path else field_name
                child._bind_runtime_context(child_path, locked_keys, on_change)

    def __setattr__(self, name, value):  # 实时发送更新信号
        if name not in {'_on_change', '_config_path', '_locked_keys'}:
            if self._config_path:
                full_path = f"{self._config_path}.{name}"
            else:
                full_path = name
            # logger.debug(f"Setting config attribute: {full_path} = {value}")
            if full_path in self._locked_keys:
                logger.warning(f"Attempt to modify locked config key: {full_path}. Blocked.")
                return
        super().__setattr__(name, value)
        if isinstance(value, ConfigBaseModel):
            child_path = f"{self._config_path}.{name}" if self._config_path else name
            self._bind_context(value, child_path)
        if self._on_change and name != "_on_change":
            self._on_change()


class LayoutAnchor(str, Enum):
    TOP_LEFT = "top_left"
    TOP_CENTER = "top_center"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_CENTER = "bottom_center"
    BOTTOM_RIGHT = "bottom_right"


class ZOrder(str, Enum):
    TOP = "top"
    BOTTOM = "bottom"
    NORMAL = "normal"

class CountdownPrecision(str, Enum):
    SECOND = "second"
    MINUTE = "minute"

class WidgetTapAction(str, Enum):  # 点击小组件触发的行为
    HIDE = "hide"  # 隐藏
    MINI_MODE = "mini_mode"  # 切换迷你模式
    FLOATING_WIDGET = "floating_widget"  # 切换浮窗模式


class AutoHideAction(str, Enum):  # 自动隐藏触发的行为
    HIDE = "hide"  # 隐藏
    MINI_MODE = "mini_mode"  # 切换迷你模式
    FLOATING_WIDGET = "floating_widget"  # 切换浮窗模式
    FULLY_HIDE = "fully_hide"  # 全部隐藏小组件


class WakeTrigger(str, Enum):
    TRAY_CLICK = "tray_click"  # 单击托盘图标
    HOTKEY = "hotkey"  # 快捷键
    BOTH = "both"  # 二者皆可


class WakeConfig(ConfigBaseModel):
    """
    唤醒配置
    """
    enabled: bool = False  # 总开关
    trigger: WakeTrigger = WakeTrigger.BOTH  # 触发方式
    hotkey: str = "F9"  # 全局快捷键

    class Config:
        use_enum_values = True
        validate_assignment = True
        validate_default = True

class WidgetEntry(ConfigBaseModel):
    type_id: str
    instance_id: str
    settings: dict[str, JsonData] | None = Field(default_factory=dict)

class LocaleConfig(ConfigBaseModel):
    """
    语言设置
    """
    language: str = QLocale.system().name()

class ScheduleDefaultDurationConfig(ConfigBaseModel):
    """
    课程默认时长
    """
    class_: int = 40  # 分钟
    break_: int = 10
    activity: int = 30

class HideInteractionsConfig(ConfigBaseModel):
    """
    隐藏交互配置
    """
    state: bool = False  # 状态
    in_class: bool = False  # 上课时
    clicked: bool = True  # 点击时
    maximized: bool = False  # 窗口最大化
    fullscreen: bool = False   # 窗口全屏
    action: AutoHideAction = AutoHideAction.HIDE  # 触发隐藏时的行为（隐藏 / 切换迷你模式 / 浮窗 / 全部隐藏）
    no_hide_subjects: list[str] = Field(default_factory=list)  # 永不自动隐藏的课程名称（对所有课表、所有隐藏触发条件生效）
    last_exempt_schedule: str = ""  # “永不自动隐藏”选择器上次查看的课表（仅用于恢复界面状态）

    class Config:
        use_enum_values = True
        validate_assignment = True

class AppConfig(ConfigBaseModel):
    """
    应用程序配置
    """
    debug_mode: bool = False
    no_logs: bool = False
    version: str = __version__
    channel: str = __version_type__
    tutorial_completed: bool = False  # 是否完成初始化
    auto_startup: bool = False  # 开机自启


class PreferencesConfig(ConfigBaseModel):
    """
    偏好设置
    """
    current_theme: str = "com.classwidgets.default"
    scale_factor: float = 1.0  # 缩放比例
    opacity: float = 1.0  # 不透明度
    widget_corner_radius: float = 22.0  # 小组件圆角半径
    widgets_anchor: LayoutAnchor = LayoutAnchor.TOP_CENTER  # 对齐方式
    widgets_offset_x: int = 0  # 水平偏移
    widgets_offset_y: int = 24  # 垂直偏移
    widgets_layer: ZOrder = ZOrder.TOP  # 小组件置顶/置底

    display: str | None = None  # 指定显示器
    mini_mode: bool = False  # 迷你
    lighting_effect: bool = True  # 光影效果
    countdown_precision: CountdownPrecision = CountdownPrecision.SECOND  # 倒计时显示精度
    shortcuts: list[str] = Field(default_factory=lambda: [
        "com.classwidgets.settings",
        "com.classwidgets.schedules",
        "com.classwidgets.plugin-plaza",
        "com.classwidgets.reschedule-day",
        "com.classwidgets.class-swap",
        "com.classwidgets.fully-hide",
    ])

    widgets_presets: dict[str, list[WidgetEntry]] = Field(
        default_factory=lambda: {
            "default": [
                WidgetEntry(type_id="classwidgets.time", instance_id="8ee721ef-ab36-4c23-834d-2c666a6739a3"),
                WidgetEntry(type_id="classwidgets.dynamicNotification", instance_id="4ccfdd24-eac1-4be0-8a09-7271af818327"),
                WidgetEntry(type_id="classwidgets.currentActivity", instance_id="87985398-2844-4c9e-b27d-6ea81cd0a2c6"),
            ]
        }
    )
    current_preset: str = "default"

    font: str = Field(default="Microsoft YaHei")  # 字体
    font_weight: int = 600  # 字重

    floating_widget_x: int | None = None  # 浮窗位置 X
    floating_widget_y: int | None = None  # 浮窗位置 Y

    class Config:
        use_enum_values = True
        extra = Extra.allow
        validate_assignment = True
        coerce_numbers_to_str = False


class InteractionsConfig(ConfigBaseModel):
    """
    交互配置
    """
    hover_fade: bool = False  # 鼠标悬停时淡出
    hide: HideInteractionsConfig = Field(default_factory=HideInteractionsConfig)  # 隐藏配置
    fully_hide: bool = False  # 全部隐藏状态（与 hide.state 独立，持久化）
    tapped_action: WidgetTapAction = WidgetTapAction.HIDE  # 点击小组件触发的行为
    wake: WakeConfig = Field(default_factory=WakeConfig)  # 唤醒配置

    class Config:
        use_enum_values = True
        validate_assignment = True


class PluginsConfig(ConfigBaseModel):
    enabled: list[str] = ["builtin.classwidgets.widgets"]
    configs: dict[str, dict[str, JsonData]] = Field(default_factory=dict)
    # Archives are downloaded while the app is running and applied on startup.
    pending_operations: list[dict[str, JsonData]] = Field(default_factory=list)
    auto_check_plaza_updates: bool = True
    auto_install_plaza_updates: bool = False

    @model_validator(mode="before")
    @classmethod
    def remove_legacy_plaza_sources(cls, values):
        if not isinstance(values, dict) or "plaza_sources" not in values:
            return values
        migrated = dict(values)
        migrated.pop("plaza_sources", None)
        return migrated

class ScheduleConfig(ConfigBaseModel):
    current_schedule: str = QCoreApplication.translate("Configs", "New Schedule 1")
    preparation_time: int = 2  # min
    default_duration: ScheduleDefaultDurationConfig = Field(default_factory=ScheduleDefaultDurationConfig)  # 默认时长
    time_offset: int = 0  # 时差偏移
    reschedule_day: dict[str, JsonData] = Field(default_factory=dict)  # 调整日程
    class_swap: dict[str, JsonData] = Field(default_factory=dict)  # 临时换课记录


class NetworkConfig(ConfigBaseModel):
    """
    网络配置
    """
    mirrors: dict[str, str] = GITHUB_MIRRORS  # 镜像源
    current_mirror: str = "gh_proxy"  # 当前镜像源
    mirror_enabled: bool = True  # 是否启用网络功能
    releases_server: str = DEFAULT_RELEASES_SERVER  # 当前选择的更新服务器（official/apac/wnam/custom）
    releases_url: str = DEFAULT_RELEASES_URL  # 已解析的更新地址（兼容旧版本，仅作镜像保存）
    custom_releases_url: str = ""  # 用户自定义的版本更新地址（独立保存）
    auto_check_updates: bool = True  # 自动检查更新

    plaza_url: str = "https://plaza.cw.rinlit.cn"

    @model_validator(mode="before")
    @classmethod
    def migrate_releases_settings(cls, values):
        """迁移旧配置，并保证 releases_url 与所选服务器保持一致。"""
        if not isinstance(values, dict):
            return values

        migrated = dict(values)
        server = str(migrated.get("releases_server") or "").strip()
        custom_url = str(migrated.get("custom_releases_url") or "").strip()
        legacy_url = str(migrated.get("releases_url") or "").strip()

        # releases_server 是唯一事实来源；缺失或非法时才从旧版 releases_url 推断。
        if server not in VALID_RELEASES_SERVERS:
            server = _releases_server_for_url(legacy_url)

        if server == CUSTOM_RELEASES_SERVER and not custom_url:
            # 旧版本把自定义地址直接写在 releases_url 里。
            if legacy_url and (
                _normalize_releases_url(legacy_url) not in BUILTIN_RELEASES_URLS
            ):
                custom_url = legacy_url
            else:
                # 自定义地址为空时回退到官方，避免保存一个不可用的更新地址。
                server = DEFAULT_RELEASES_SERVER

        migrated["releases_server"] = server
        migrated["custom_releases_url"] = custom_url
        migrated["releases_url"] = _releases_url_for_server(server, custom_url)
        return migrated

    def resolve_releases_url(self) -> str:
        """返回当前选择实际应该请求的更新地址。"""
        if self.releases_server == CUSTOM_RELEASES_SERVER:
            return self.custom_releases_url.strip()
        if self.releases_server in RELEASES_SERVERS:
            return RELEASES_SERVERS[self.releases_server]
        return self.releases_url.strip() or DEFAULT_RELEASES_URL


class NotificationsConfig(ConfigBaseModel):
    """
    所有通知配置，包括全局设置和各提供者配置
    """
    enabled: bool = True  # 全局通知开关
    default_sound: str | None = None  # 默认铃声
    volume: float = 0.7  # 通知音量 (0.0-1.0)
    providers: dict[str, NotificationProviderConfig] = Field(default_factory=dict)
    default_duration: int = 8000 # ms 默认通知时长

    # 按通知级别设置的默认音频文件（默认为空字符串）
    level_sounds: dict[int, str] = Field(default_factory=lambda: {
        0: "",     # INFO - 普通提示音
        1: "",     # ANNOUNCEMENT - 上下课提醒音
        2: "",     # WARNING - 警告音
        3: ""      # SYSTEM - 系统音
    })

    class Config:
        extra = Extra.allow
        validate_assignment = True
