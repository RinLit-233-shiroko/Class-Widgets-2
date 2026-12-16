import platform
from datetime import datetime
from pathlib import Path

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from loguru import logger
from pydantic import Field, PrivateAttr
from PySide6.QtCore import QObject, QTimer, Signal, Property, Slot
from PySide6.QtQml import QJSValue

from typing import Optional

from .model import AppConfig, ScheduleConfig, PreferencesConfig, PluginsConfig, LocaleConfig, InteractionsConfig, \
    ConfigBaseModel, NetworkConfig, NotificationsConfig
from src import __version__, __version_type__


class RootConfig(ConfigBaseModel):
    app: AppConfig = Field(default_factory=AppConfig)
    locale: LocaleConfig = Field(default_factory=LocaleConfig)
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    preferences: PreferencesConfig = Field(default_factory=PreferencesConfig)
    interactions: InteractionsConfig = Field(default_factory=InteractionsConfig)
    plugins: PluginsConfig = Field(default_factory=PluginsConfig)
    network: NetworkConfig = Field(default_factory=NetworkConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)

    _on_change: callable = PrivateAttr(default=None)

    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        if self._on_change and name != "_on_change":
            self._on_change()


# 配置管理器
class ConfigManager(QObject):
    configChanged = Signal()

    def __init__(self, path: Path, filename: str):
        super().__init__()
        self.path = Path(path)
        self.filename = filename
        self.full_path = self.path / filename

        self._config = RootConfig()

        self.save_timer = QTimer(self)
        self.save_timer.setInterval(1000 * 60)  # 1分钟保存一次
        self.save_timer.timeout.connect(self.save)

        self.locked_keys: set[str] = set()
        self._runtime_overrides: dict[str, object] = {}
        self._runtime_override_originals: dict[str, object] = {}

        self._bind_nested_on_change(self._config)

    def _bind_nested_on_change(self, obj, path: Optional[str] = None):
        """
        递归绑定 _on_change 给所有嵌套的 ConfigBaseModel；并且传递路径
        """
        obj._on_change = lambda: (self.configChanged.emit())
        obj._config_path = path
        obj._locked_keys = self.locked_keys
        for field_name in type(obj).model_fields:
            value = getattr(obj, field_name)
            if isinstance(value, ConfigBaseModel):
                child_path = (
                    f"{path}.{field_name}"
                    if path
                    else field_name
                )
                self._bind_nested_on_change(value, child_path) 

    def _ensure_defaults(self):
        """确保在 QApplication 存在时，填充"""
        # 版本号检查
        if (self._config.app.version != __version__
                or self._config.app.channel != __version_type__):
            logger.warning(f"Config version mismatch: {self._config.app.version} {self._config.app.channel}"
                           f"!= {__version__} {__version_type__}")
            self._config.app.version = __version__
            self._config.app.channel = __version_type__

        # 字体设置
        app = QApplication.instance()
        if not app:
            return

        if not self._config.preferences.font:
            if platform.system() == "Windows":
                self._config.preferences.font = "Microsoft YaHei"
            else:
                self._config.preferences.font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()

    def _clean_useless_configs(self):
        """
        清理无用的配置项
        """
        outdated_reschedule_days = []

        for day in self._config.schedule.reschedule_day:
            if datetime.now().strftime('%Y-%m-%d') > day:
                outdated_reschedule_days.append(day)

        for day in outdated_reschedule_days:
            self._config.schedule.reschedule_day.pop(day)

        logger.info(f"Cleaned useless configs.")

    def load_config(self):
        self._runtime_overrides.clear()
        self._runtime_override_originals.clear()
        if self.full_path.exists():
            try:
                data = self.full_path.read_text(encoding="utf-8")
                self._config = RootConfig.model_validate_json(data)

                self._bind_nested_on_change(self._config)
                self._ensure_defaults()
                self._clean_useless_configs()
                title = "{:#^80s}".format(f" Class Widgets {__version__}-{__version_type__} ")
                logger.info(f"{title} \nloaded config: {self.full_path}")
            except Exception as e:
                logger.warning(f"Load config failed: {e}, use default config")
        self.save()

    @staticmethod
    def _resolve_config_field(model, key: str):
        parts = key.split(".")
        target = model
        for part in parts[:-1]:
            target = getattr(target, part)
        return target, parts[-1]

    def set_runtime_override(self, key: str, value) -> None:
        """Override a config value for this process without persisting it."""
        target, field = self._resolve_config_field(self._config, key)
        if key not in self._runtime_override_originals:
            self._runtime_override_originals[key] = getattr(target, field)
        self._runtime_overrides[key] = value
        setattr(target, field, value)

    def save(self, silent=False):
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            # Persist the original values; dev overrides only apply to this process.
            restored = []
            for key, original in self._runtime_override_originals.items():
                target, field = self._resolve_config_field(self._config, key)
                restored.append((target, field, getattr(target, field)))
                object.__setattr__(target, field, original)
            try:
                content = self._config.model_dump_json(indent=4)
            finally:
                for target, field, current in restored:
                    object.__setattr__(target, field, current)
            self.full_path.write_text(content, encoding="utf-8")
            if not silent:
                logger.success(f"Save config success: {self.full_path}")
        except Exception as e:
            logger.error(f"Save config failed: {e}")

    def __getattr__(self, name: str):
        """代理属性获取"""
        if name == '_config':
            return self.__dict__['_config']

        return getattr(self._config, name)

    def lock(self, keys: str | list[str] | set[str]):
        """锁定配置项"""
        if isinstance(keys, str):
            keys = {keys}
        self.locked_keys.update(keys)
        logger.info(f"Locked config keys: {keys}")

    def unlock(self, keys: str | list[str] | set[str]):
        """解锁配置项"""
        if isinstance(keys, str):
            keys = {keys}
        self.locked_keys.difference_update(keys)
        logger.info(f"Unlocked config keys: {keys}")

    @Slot(str, result=bool)
    def isKeyLocked(self, key: str) -> bool:
        """检查配置项是否被锁定"""
        # logger.debug(f"Checking if config key is locked: {key}, locked_keys={self.locked_keys}")
        return key in self.locked_keys

    @Property('QVariant', notify=configChanged)
    def data(self):
        return self._config.model_dump()  # 整个配置转 dict

    @Slot(str, "QVariant")
    def set(self, key: str, value) -> None:
        if self.isKeyLocked(key):
            logger.warning(f"Attempt to modify locked config key: {key}. Blocked.")
            return

        # 将QML传入的JS数组显式转成list
        if isinstance(value, QJSValue):
            if value.isArray():
                arr = []
                length = value.property("length").toInt()
                for i in range(length):
                    item = value.property(str(i))
                    arr.append(item.toVariant())
                value = arr
            else:
                value = value.toVariant()

        keys = key.split('.')  # 支持点分层，如 "preferences.current_theme"
        cfg = self._config
        for k in keys[:-1]:
            cfg = getattr(cfg, k)

        last_key = keys[-1]

        # 如果最后一级是 dict，就赋值到 dict 的键
        if isinstance(cfg, dict):
            if cfg.get(last_key) == value:
                return
            cfg[last_key] = value
            self._config._on_change()
        else:
            if getattr(cfg, last_key) == value:
                return
            setattr(cfg, last_key, value)

    @Slot(str, str, "QVariant")
    def setPlugin(self, plugin_id: str, key: str, value) -> None:
        """设置插件配置（同时更新运行时模型）"""
        # 先更新 dict 存储
        plugin_cfg: dict = self._config.plugins.configs.get(plugin_id)
        if plugin_cfg is None:
            plugin_cfg = {}
            self._config.plugins.configs[plugin_id] = plugin_cfg

        # 更新 dict
        keys = key.split(".")
        cfg = plugin_cfg
        for k in keys[:-1]:
            if k not in cfg or not isinstance(cfg[k], dict):
                cfg[k] = {}
            cfg = cfg[k]

        cfg[keys[-1]] = value

        # 如果存在运行时模型，同步更新
        if hasattr(self, '_api') and hasattr(self._api, '_plugin_models'):
            model = self._api._plugin_models.get(plugin_id)
            if model:
                try:
                    # 使用 setattr 设置值，会触发模型的 _on_change
                    obj = model
                    for k in keys[:-1]:
                        obj = getattr(obj, k)
                    setattr(obj, keys[-1], value)
                except Exception as e:
                    logger.error(f"Failed to update runtime model for {plugin_id}: {e}")

        self._config._on_change()
        self.configChanged.emit()
