from __future__ import annotations

import sys
import time
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Protocol

from loguru import logger
from PySide6.QtCore import (
    Property,
    QCoreApplication,
    QObject,
    QPoint,
    QProcess,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from src.bootstrap import (
    get_dev_launch_options,
    get_x11_compat_report,
    is_x11_compat_active,
    is_x11_compat_notice_pending,
    was_x11_compat_auto_enabled,
)
from src.core import CONFIGS_PATH, QML_PATH
from src.core.crash import CrashHandler, CrashReport, PluginRecord
from src.core.storage.directories import LOGS_PATH, SCHEDULES_PATH, PathManager
from src.core.storage.migration import prepare_work_directory
from src.core.themes.recovery import ThemeRecoveryController
from src.core.utils.platform import PlatformIntegration
from src.core.utils.safe_mode import safe_mode_requested

if TYPE_CHECKING:
    from src.core.automations.manager import AutomationManager
    from src.core.notification.manager import NotificationManager, NotificationService
    from src.core.plugin.api import PluginAPI
    from src.core.plugin.manager import PluginManager
    from src.core.schedule import ScheduleManager, ScheduleRuntime
    from src.core.schedule.editor import ScheduleEditor
    from src.core.schedule.swapper import ClassSwapManager
    from src.core.themes import ThemeManager
    from src.core.timer import UnionUpdateTimer
    from src.core.updater.bridge import UpdaterBridge
    from src.core.utils import AppTranslator, UtilsBackend
    from src.core.widgets import WidgetListModel, WidgetsWindow
    from src.core.windows.manager import AppWindowManager
    from src.core.windows.tray import TrayIcon

# runtime imports
from src.core.automations.manager import AutomationManager
from src.core.config.manager import ConfigManager
from src.core.notification import (
    NotificationData,
    NotificationLevel,
    NotificationManager,
    NotificationService,
)
from src.core.plugin.api import PluginAPI
from src.core.plugin.manager import PluginManager
from src.core.schedule import ScheduleManager, ScheduleRuntime
from src.core.schedule.editor import ScheduleEditor
from src.core.schedule.swapper import ClassSwapManager
from src.core.themes import ThemeManager
from src.core.timer import UnionUpdateTimer
from src.core.updater import UpdaterBridge
from src.core.utils import AppTranslator, UtilsBackend
from src.core.widgets import WidgetListModel, WidgetsWindow
from src.core.windows.manager import AppWindowManager
from src.core.windows.wake import WakeController


class QmlContextWindow(Protocol):
    engine: Any


class StartupState(Enum):
    CREATED = auto()
    WAITING_FOR_TUTORIAL = auto()
    INITIALIZING = auto()
    RUNNING = auto()
    FAILED = auto()


class AppCentral(QObject):  # Class Widgets 的中枢
    _instance: AppCentral | None = None
    _BUILTIN_SHORTCUT_NAMES = {
        "com.classwidgets.settings": "Settings",
        "com.classwidgets.schedules": "Schedules",
        "com.classwidgets.plugin-plaza": "Plugin Plaza",
        "com.classwidgets.reschedule-day": "Reschedule Day",
        "com.classwidgets.class-swap": "Class Swap",
        "com.classwidgets.fully-hide": "Completely Hide",
    }

    updated = Signal()
    initialized = Signal()
    togglePanel = Signal(QPoint)
    widgetRegistered = Signal(str)  # 新增：widget注册信号
    retranslate = Signal()  # 新增：翻译信号
    trayShortcutRequested = Signal(str)
    restartRequiredChanged = Signal(bool)  # 新增：需要重启以应用更改

    def __init__(self) -> None:  # 初始化
        super().__init__()

        # Singleton pattern - store instance
        if AppCentral._instance is not None:
            raise RuntimeError("AppCentral is a singleton. Use AppCentral.instance() instead.")
        prepare_work_directory()
        AppCentral._instance = self

        self._startup_state = StartupState.CREATED
        self._safe_mode = safe_mode_requested()
        self._started_at = time.monotonic()
        self._startup_swap_restore_pending: bool = False
        self._startup_swap_restore_scheduled: bool = False
        self._startup_prompt_queue: list[str] = []
        self._startup_prompt_active: str | None = None
        self._cleanup_started = False
        self._restart_requested = False
        self._restart_required = False  # 是否有待应用的重启（UI 提示用）
        self._initialize_cores()
        # 崩溃处理必须在其它子系统之前就绪，才能捕获启动期间的异常。
        self.crash_handler = CrashHandler(self)
        self.crash_handler.set_context_provider(self._crash_context)
        self.crash_handler.crashReported.connect(self._on_crash_reported)
        self.crash_handler.install()
        self.platform = PlatformIntegration(self.app_instance)
        self.instance_guard = self.platform.instance_guard
        self.multi_instances = self.platform.multi_instances
        self.platform.initialize()
        self._initialize_notification()
        self._initialize_schedule_components()
        self._initialize_utils()
        self._initialize_ui_components()
        self.app_instance.aboutToQuit.connect(self.cleanup)
        for level, message in get_x11_compat_report():
            log_method = getattr(logger, level, logger.info)
            log_method(message)
        logger.info("AppCentral initialization completed")

    @classmethod
    def instance(cls) -> AppCentral:
        """获取 AppCentral 单例实例"""
        if cls._instance is None:
            raise RuntimeError("AppCentral instance not created. Create an instance first.")
        return cls._instance

    def _initialize_cores(self) -> None:
        """初始化核心"""
        self.app_instance: QApplication | None = QApplication.instance()
        self.path_manager: PathManager = PathManager()  # 统一路径管理
        self.configs: ConfigManager = ConfigManager(path=CONFIGS_PATH, filename="configs.json")
        if self._safe_mode:
            # 安全模式只跳过外部插件与主题：配置照常读取，也照常写回。
            logger.warning(
                "Safe mode enabled: external plugins and themes will not be loaded"
            )
        self.theme_manager: ThemeManager = ThemeManager(self)
        self.widgets_model: WidgetListModel = WidgetListModel(self)
        self.tray_icon: TrayIcon | None = None
        self.window_manager: AppWindowManager = AppWindowManager(self)
        self.window_manager.windowClosed.connect(self._on_window_closed)
        self.wake_controller: WakeController = WakeController(
            self.configs,
            lambda: getattr(self, "widgets_window", None),
            self,
        )
        self.wake_controller.panelRequested.connect(self.togglePanel)

    def _initialize_notification(self) -> None:
        """初始化通知系统"""
        self._notification: NotificationManager = NotificationManager(config_manager=self.configs, app_central=self)
        self.notification_service: NotificationService = NotificationService(self._notification, self.configs)

    def _initialize_utils(self) -> None:
        self.plugin_api: PluginAPI = PluginAPI(self)
        self.app_translator: AppTranslator = AppTranslator(self)
        self._register_shortcuts()
        self.plugin_manager: PluginManager = PluginManager(self.plugin_api, self)
        self.utils_backend: UtilsBackend = UtilsBackend(self)
        self.automation_manager: AutomationManager = AutomationManager(self)
        self.updater_bridge: UpdaterBridge = UpdaterBridge(self)

    def _register_shortcuts(self) -> None:
        shortcuts = self.plugin_api.ui
        shortcuts.register_shortcut(
            "com.classwidgets.settings",
            QCoreApplication.translate("Shortcuts", "Settings"),
            self.path_manager.images("icons/cw2_settings.png"),
            self.window_manager.open_settings,
        )
        shortcuts.register_shortcut(
            "com.classwidgets.schedules",
            QCoreApplication.translate("Shortcuts", "Schedules"),
            self.path_manager.images("icons/cw2_editor.png"),
            self.window_manager.open_editor,
        )
        if not self._safe_mode:
            # 安全模式下不应当注册插件广场快捷方式
            shortcuts.register_shortcut(
                "com.classwidgets.plugin-plaza",
                QCoreApplication.translate("Shortcuts", "Plugin Plaza"),
                self.path_manager.images("icons/cw2_plugin.png"),
                self.window_manager.open_plugin_plaza,
            )
        shortcuts.register_shortcut(
            "com.classwidgets.reschedule-day",
            QCoreApplication.translate("Shortcuts", "Reschedule Day"),
            "ic_fluent_calendar_arrow_counterclockwise_20_regular",
            self._request_reschedule_day_shortcut,
        )
        shortcuts.register_shortcut(
            "com.classwidgets.class-swap",
            QCoreApplication.translate("Shortcuts", "Class Swap"),
            "ic_fluent_arrow_swap_20_regular",
            self.window_manager.open_class_swap,
        )
        shortcuts.register_shortcut(
            "com.classwidgets.fully-hide",
            QCoreApplication.translate("Shortcuts", "Completely Hide"),
            "ic_fluent_slide_hide_20_regular",
            self.wake_controller.toggleFullyHide,
        )

    def _request_reschedule_day_shortcut(self) -> bool:
        self.trayShortcutRequested.emit("com.classwidgets.reschedule-day")
        return False

    def _retranslate_builtin_shortcuts(self) -> None:
        shortcuts = self.plugin_api.ui
        for shortcut_id, source_text in self._BUILTIN_SHORTCUT_NAMES.items():
            shortcuts.set_shortcut_name(
                shortcut_id,
                QCoreApplication.translate("Shortcuts", source_text),
            )

    def _initialize_schedule_components(self):
        """初始化调度相关组件"""
        self.union_update_timer: UnionUpdateTimer = UnionUpdateTimer()
        self.schedule_manager: ScheduleManager = ScheduleManager(SCHEDULES_PATH, self)

        self.runtime: ScheduleRuntime = ScheduleRuntime(self)
        self._schedule_editor: ScheduleEditor = ScheduleEditor(self.schedule_manager)
        self._class_swap_manager: ClassSwapManager = ClassSwapManager(self)

    def _initialize_ui_components(self):
        """初始化启动必需的UI组件"""
        self.widgets_window: WidgetsWindow = WidgetsWindow(self)
        self.widgets_window.qmlReady.connect(self._schedule_startup_swap_restore_prompt)
        self.theme_recovery = ThemeRecoveryController(
            self.theme_manager,
            self.window_manager,
            self,
        )
        self.widgets_window.themeLoadFailed.connect(self.theme_recovery.handle_failure)
        if self.multi_instances:
            self.window_manager.ensure("single_instance")

    def run(self) -> None:  # 运行
        self._load_config()  # 加载配置
        self._load_translator()  # 加载翻译

        if self.multi_instances:
            if not (getattr(sys, "frozen", False) and sys.platform == "darwin"):
                logger.info("Not running in a frozen macOS app. Skipped single instance check.")
                self.quit()
            self.window_manager.open_single_instance_dialog()
        else:
            self.init()

    @Slot()
    def init(self) -> None:
        if self._startup_state is not StartupState.CREATED:
            logger.warning(
                "Ignoring duplicate initialization request in state {}",
                self._startup_state.name,
            )
            return

        # 如果教程未完成，先显示引导窗口
        if not getattr(self.configs.app, "tutorial_completed", False):
            logger.info("Tutorial not completed, showing tutorial window first.")
            self._startup_state = StartupState.WAITING_FOR_TUTORIAL
            self.window_manager.open_tutorial()
            return  # 中断后续初始化流程，教程窗口负责完成设置后重启

        self._startup_state = StartupState.INITIALIZING
        try:
            self._setup_logging()  # 设置日志
            self._load_schedule()  # 加载课程表
            self._load_class_swap()  # 加载换课记录（跨天清理）
            self._startup_swap_restore_pending = self._class_swap_manager.hasTodaySwaps()

            self._load_runtime()  # 加载运行时(以及插件)
            self._init_tray_icon()  # 初始化托盘图标
            self.wake_controller.sync_hotkey()  # 按当前配置注册唤醒全局热键
            self._run_utils()
        except Exception as error:
            self._startup_state = StartupState.FAILED
            logger.exception("Application initialization failed")
            self.crash_handler.report_exception(
                type(error), error, error.__traceback__, source="startup"
            )
            return

        self._startup_state = StartupState.RUNNING
        self.initialized.emit()
        logger.info("Initialization completed.")
        self._schedule_startup_swap_restore_prompt()
        self._schedule_x11_compat_notice()

    @Slot()
    def _schedule_startup_swap_restore_prompt(self) -> None:
        if (
            self._startup_state is not StartupState.RUNNING
            or not self._startup_swap_restore_pending
            or self._startup_swap_restore_scheduled
            or not self.widgets_window.is_qml_ready
        ):
            return

        self._startup_swap_restore_scheduled = True
        self._enqueue_startup_prompt("class_swap_restore")

    @Slot()
    def _schedule_x11_compat_notice(self) -> None:
        if self._startup_state is not StartupState.RUNNING:
            return
        if not self._should_show_x11_compat_notice():
            return
        self._enqueue_startup_prompt("x11_compat_notice")

    def _should_show_x11_compat_notice(self) -> bool:
        if not is_x11_compat_active():
            return False
        return (
            was_x11_compat_auto_enabled()
            or is_x11_compat_notice_pending()
            or bool(getattr(self.configs.preferences, "x11_compat_notice_pending", False))
        )

    def _enqueue_startup_prompt(self, name: str) -> None:
        if name == self._startup_prompt_active or name in self._startup_prompt_queue:
            return
        self._startup_prompt_queue.append(name)
        self._drain_startup_prompts()

    def _drain_startup_prompts(self) -> None:
        if (
            self._startup_state is not StartupState.RUNNING
            or self._cleanup_started
            or self._startup_prompt_active is not None
        ):
            return
        if self.window_manager.is_open("whatsnew"):
            return

        while self._startup_prompt_queue:
            name = self._startup_prompt_queue.pop(0)
            if name == "class_swap_restore":
                if not self._startup_swap_restore_pending:
                    self._startup_swap_restore_scheduled = False
                    continue
                logger.warning("Detected temporary class swaps for today on startup, prompting user for action")
                self.window_manager.open_class_swap_restore()
            elif name == "x11_compat_notice":
                if not self._should_show_x11_compat_notice():
                    continue
                self.window_manager.open_x11_compat_notice()
            else:
                continue

            if not self.window_manager.is_open(name):
                logger.error("Startup prompt '{}' did not open correctly", name)
                continue
            self._startup_prompt_active = name
            return

    def _on_window_closed(self, name: str) -> None:
        if name == self._startup_prompt_active:
            self._startup_prompt_active = None
            if name == "class_swap_restore" and self._startup_swap_restore_pending:
                self._startup_swap_restore_pending = False
                self._startup_swap_restore_scheduled = False
        if name in ("whatsnew", "class_swap_restore", "x11_compat_notice"):
            QTimer.singleShot(0, self._drain_startup_prompts)

    def dismiss_x11_compat_notice(self) -> None:
        if getattr(self.configs.preferences, "x11_compat_notice_pending", False):
            self.configs.preferences.x11_compat_notice_pending = False
            self.configs.save(silent=True)

    @Slot(str)
    def reportThemeLoadFailure(self, source: str = "") -> None:
        """Keep the existing QML entry point while delegating recovery."""
        self.widgets_window.abort_theme_reload()
        self.theme_recovery.report_component_failure(source)

    @Slot()
    def reportThemeLoadReady(self) -> None:
        """Confirm the active theme before reloading ordinary widgets."""
        self.widgets_window.confirm_theme_load_ready()

    def resolve_class_swap_restore(self, *, discard: bool) -> None:
        if discard:
            self._class_swap_manager.discardTodaySwaps()
        self._startup_swap_restore_pending = False
        self._startup_swap_restore_scheduled = False

    def has_today_class_swaps(self) -> bool:
        return self._class_swap_manager.hasTodaySwaps()



    def _load_config(self) -> None:
        """加载和验证配置"""
        self.configs.load_config()
        dev_options = get_dev_launch_options()
        if dev_options.plugin_dirs or dev_options.work_dir is not None:
            self.configs.set_runtime_override("app.tutorial_completed", True)
            self.configs.set_runtime_override("app.debug_mode", True)
            logger.info("Dev mode: tutorial_completed and debug_mode defaulted to True")
        if was_x11_compat_auto_enabled():
            self.configs.preferences.x11_compat_mode = True
            self.configs.preferences.x11_compat_notice_pending = True
            self.configs.save(silent=True)
        elif (
            getattr(self.configs.preferences, "x11_compat_notice_pending", False)
            and not getattr(self.configs.preferences, "x11_compat_mode", False)
        ):
            self.configs.preferences.x11_compat_notice_pending = False
            self.configs.save(silent=True)

    def _load_class_swap(self) -> None:
        """加载换课记录，跨天时自动清理"""
        self._class_swap_manager.loadSwapRecords()

    def update(self) -> None:
        self.runtime.refresh()
        self.updated.emit()  # 发送信号

    def cleanup(self) -> None:
        if self._cleanup_started:
            return
        self._cleanup_started = True

        # 每一项都在 try 内解析属性：崩溃发生在启动完成前时也要能安全退出。
        cleanup_steps = (
            ("configuration save", lambda: self._save_config_on_exit()),
            ("update timer stop", lambda: self.union_update_timer.stop()),
            ("main window release", lambda: self.widgets_window.release()),
            ("auxiliary window release", lambda: self.window_manager.release_all()),
            ("plugin cleanup", lambda: self.plugin_manager.cleanup()),
            ("RinUI theme cleanup", lambda: self.widgets_window.theme_manager.clean_up()),
            ("global hotkey cleanup", self.wake_controller.cleanup),
            ("tray icon cleanup", lambda: self._cleanup_tray_icon()),
            ("single instance lock release", lambda: self.instance_guard.release()),
            ("crash handler uninstall", self.crash_handler.uninstall),
        )
        for step_name, cleanup_step in cleanup_steps:
            try:
                cleanup_step()
            except Exception:
                logger.exception("Failed during {}", step_name)
        logger.info("Clean up.")

    @Property(QObject, notify=initialized)
    def scheduleRuntime(self) -> QObject:  # 运行时
        return self.runtime

    @Property(QObject)
    def notification(self) -> QObject:
        return self._notification

    notification: NotificationManager

    @Property(QObject, notify=initialized)
    def scheduleEditor(self) -> QObject:  # 课程表编辑器
        return self._schedule_editor

    @Property(QObject, notify=initialized)
    def classSwapManager(self):  # 换课管理器
        return self._class_swap_manager

    @Property(QObject, notify=updated)
    def scheduleManager(self):  # 课程表管理器
        return self.schedule_manager

    @Property(QObject, notify=initialized)
    def translator(self):
        return self.app_translator

    @Property(QObject, notify=initialized)
    def themeManager(self):
        return self.theme_manager

    @Property(dict, notify=initialized)
    def globalConfig(self):  # 旧接口（仅 Debugger 使用）
        return self.configs.data

    @Slot()
    def quit(self):
        self.app_instance.quit()

    @Slot()
    @Slot(str)
    def restart(self, extra_argument: str | None = None):
        if self._restart_requested:
            return

        self._restart_requested = True
        arguments = list(sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv)
        if extra_argument and extra_argument not in arguments:
            arguments.append(extra_argument)
        # The replacement process reads config before this process exits, so persist
        # pending changes (including X Compatible Mode) before launching it.
        try:
            self.configs.save(silent=True)
        except Exception:
            logger.exception("Failed to save configuration before restart")
        # 崩溃后重启时 instance_guard 可能还不存在，必须容忍。
        guard = getattr(self, "instance_guard", None)
        if guard is not None:
            guard.release()
        if not QProcess.startDetached(sys.executable, arguments):
            if guard is not None:
                guard.try_acquire()
            self._restart_requested = False
            logger.error("Failed to start replacement process for restart")
            return

        self.app_instance.quit()

    @Slot()
    def restartInSafeMode(self) -> None:
        """以安全模式重新启动（设置的"关于"页面与崩溃报告共用此入口）。"""
        logger.warning("Restarting in safe mode on user request")
        self.restart("--safe-mode")

    @Property(bool, notify=restartRequiredChanged)
    def restartRequired(self) -> bool:
        """是否有待应用的重启（供 UI 显示重启提示按钮）"""
        return self._restart_required

    @Slot()
    def markRestartRequired(self) -> None:
        """标记需要重启以应用更改（如插件启用/禁用状态变化）"""
        if self._restart_required:
            return
        self._restart_required = True
        self.restartRequiredChanged.emit(True)

    def setup_qml_context(self, window: QmlContextWindow) -> None:
        """
        为窗口设置标准的QML上下文属性

        Args:
            window: RinUIWindow实例
        """
        context = window.engine.rootContext()
        window.engine.addImportPath(QML_PATH)
        context.setContextProperty("WidgetsModel", self.widgets_model)
        context.setContextProperty("Configs", self.configs)
        context.setContextProperty("CWThemeManager", self.theme_manager)
        context.setContextProperty("PluginManager", self.plugin_manager)
        context.setContextProperty("AppCentral", self)
        context.setContextProperty("WindowManager", self.window_manager)
        context.setContextProperty("PathManager", self.path_manager)
        context.setContextProperty("ClassSwapManager", self._class_swap_manager)
        context.setContextProperty("UtilsBackend", self.utils_backend)

    @staticmethod
    def clean_qml_context(window):
        """
        为窗口设置标准的QML上下文属性
        """
        context = window.engine.rootContext()
        context.setContextProperty("WidgetsModel", None)
        context.setContextProperty("Configs", None)
        context.setContextProperty("ThemeManager", None)
        context.setContextProperty("PluginManager", None)
        context.setContextProperty("AppCentral", None)
        context.setContextProperty("WindowManager", None)
        context.setContextProperty("PathManager", None)
        context.setContextProperty("UtilsBackend", None)
        context.setContextProperty("backend", None)

    def _load_schedule(self) -> None:
        """加载课程表"""
        self.schedule_manager.load(self.configs.schedule.current_schedule)

    def _load_interactions(self) -> None:
        """加载交互"""

    def _load_translator(self) -> None:
        """加载翻译"""
        self.app_translator.languageChanged.connect(self._retranslate_builtin_shortcuts)
        self.app_translator.languageChanged.connect(lambda: self.retranslate.emit())
        self.app_translator.setLanguage(self.configs.locale.language)

    def _load_runtime(self) -> None:
        self.runtime.refresh(self.schedule_manager.schedule)
        self._setup_connections()
        self._load_theme_and_plugins()

    def _setup_connections(self) -> None:
        """设置runtime连接"""
        self.union_update_timer.tick.connect(self.update)
        self.union_update_timer.tick.connect(self.automation_manager.update)
        self.schedule_manager.scheduleModified.connect(self.runtime.schedule_refresh)
        self._class_swap_manager.updated.connect(self.update)

        self.union_update_timer.start()

    def _run_utils(self) -> None:
        self.automation_manager.init_builtin_tasks()
        self.widgets_window.run()

        if self._safe_mode:
            self._notify_safe_mode()

        if "--update-done" in sys.argv:
            sys.argv.remove("--update-done")
            self.window_manager.open_whatsnew()
            self.updater_bridge.update_complete()

    def _load_theme_and_plugins(self) -> None:
        """主题和插件"""
        logger.info("Loading themes and plugins...")
        self.theme_manager.load()
        logger.info("Themes loaded successfully")

        # Plugin files must only change before the plugin scan/load phase.
        self.plugin_manager.set_enabled_plugins(self.configs.plugins.enabled)
        if self._safe_mode:
            # 待处理的插件安装/卸载属于外部插件操作，留到下次正常启动再执行。
            logger.warning("Safe mode: skipping deferred plugin operations")
        else:
            self.plugin_manager.apply_pending_operations()
        # 加载插件（内置+外部）
        self.plugin_manager.scan()  # 延迟扫描插件，确保翻译器已加载
        self.plugin_manager.load_plugins()
        # raise

    def _init_tray_icon(self) -> None:
        from src.core.windows.tray import TrayIcon

        self.tray_icon = TrayIcon()
        self.tray_icon.leftClicked.connect(self.wake_controller.on_tray_left_clicked)
        self.tray_icon.togglePanel.connect(self._on_tray_toggle)

    def _cleanup_tray_icon(self) -> None:
        if self.tray_icon is not None:
            self.tray_icon.cleanup()
            self.tray_icon = None

    def _setup_logging(self) -> None:
        """根据 Configs.app.no_logs 决定是否写日志到文件"""
        no_logs = getattr(self.configs.app, "no_logs", False)

        if not no_logs:
            log_path = LOGS_PATH / "ClassWidgets-{time}.log"
            logger.add(
                log_path,
                rotation="1 MB",
                retention="7 days", # save for 7 days
                encoding="utf-8",
                enqueue=True,
                backtrace=True,
                diagnose=True
            )
            logger.info(f"File logging enabled at {log_path}")
        else:
            logger.info("File logging disabled by configuration")

    def _on_tray_toggle(self, pos: QPoint) -> None:
        self.togglePanel.emit(pos)

    @Property(QObject, constant=True)
    def wake(self) -> QObject:
        return self.wake_controller

    @Slot()
    def openDebugger(self) -> None:
        """显示调试器"""
        if not self.configs.app.debug_mode:
            logger.error("Looks like you tried to open the debugger without debug mode enabled, zako~")
            return
        self.window_manager.open_debugger()

    @Slot()
    def toggleWidgetsEditMode(self) -> None:
        """切换小组件编辑模式"""
        if not self.widgets_window:
            return

        root = self.widgets_window.root_window
        if not root:
            return

        widgets_loader = root.findChild(QObject, "widgetsLoader")
        if widgets_loader:
            root.raise_()
            current = widgets_loader.property("editMode")
            widgets_loader.setProperty("editMode", not current)

    @Slot(str, str, result=QFont)
    def getQFont(self, target_font: str, fallback_font: str = "Microsoft YaHei") -> QFont:
        """
        构造一个带 fallback 的 QFont 对象。

        :param target_font: 用户选择的主字体
        :param fallback_font: fallback 字体
        :return: QFont 对象
        """
        families = [
            family.strip()
            for family in (target_font, fallback_font)
            if family and family.strip()
        ]
        f = QFont()
        f.setFamilies(families)
        f.setStyleHint(QFont.StyleHint.SansSerif)
        return f

    # ---------------- 崩溃处理 / crash handling ----------------
    @Property(bool, constant=True)
    def safeMode(self) -> bool:
        """当前是否以安全模式运行。"""
        return self._safe_mode

    def _crash_context(self) -> dict:
        """崩溃报告需要的运行时信息。"""
        return {
            "uptime": time.monotonic() - self._started_at,
            "plugin_count": len(getattr(self.plugin_manager, "metas", None) or []),
            "theme_id": self.theme_manager.currentTheme,
            "safe_mode": self._safe_mode,
            "plugins": self._plugin_records(),
            "active_plugin_id": self._active_plugin_id(),
        }

    def _plugin_records(self) -> list[PluginRecord]:
        """把插件清单整理成崩溃归因要用的记录。

        任何一步拿不到都退化成空清单：归因是锦上添花，绝不能在崩溃路径上再抛一次。
        """
        records: list[PluginRecord] = []
        try:
            metas = getattr(self.plugin_manager, "metas", None) or []
        except Exception:
            return records

        for meta in metas:
            try:
                plugin_id = str(meta.get("id", "") or "")
                if not plugin_id:
                    continue
                records.append(
                    PluginRecord(
                        plugin_id=plugin_id,
                        name=str(meta.get("name", "") or ""),
                        version=str(meta.get("version", "") or ""),
                        icon=self._plugin_icon_url(meta.get("icon")),
                        path=str(meta.get("_path") or ""),
                        builtin=meta.get("_type") == "builtin",
                    )
                )
            except Exception:
                logger.exception("Failed to describe a plugin for crash attribution")
        return records

    @staticmethod
    def _plugin_icon_url(icon) -> str:
        """把插件清单里的 icon 统一成 QML 能直接用的字符串。

        插件清单里的 icon 是 ``QUrl``（见 :meth:`PluginManager.scan`），而 PySide6 的
        ``str(QUrl)`` 返回的是 repr —— ``PySide6.QtCore.QUrl('file:///...')``，
        直接塞给 ``Image.source`` 只会得到一张空图，必须走 ``toString()``。
        """
        if icon is None:
            return ""
        to_string = getattr(icon, "toString", None)
        if callable(to_string):
            try:
                return str(to_string)
            except Exception:
                logger.exception("Failed to convert a plugin icon URL")
                return ""
        return str(icon or "")

    def _active_plugin_id(self) -> str:
        """当前正持有 API 上下文的插件（插件生命周期回调期间）。"""
        try:
            plugin = getattr(self.plugin_api, "current_plugin", None)
            meta = getattr(plugin, "meta", None) or {}
            return str(meta.get("id", "") or "")
        except Exception:
            return ""

    @Slot(object)
    def _on_crash_reported(self, report: CrashReport) -> None:
        """把崩溃报告交给报告窗口（可能来自非 UI 线程，信号会自动排队）。"""
        self.window_manager.open_problem_report(report)

    @Slot()
    def ignore_crash(self) -> None:
        """用户选择忽略问题：只关闭报告窗口，绝不退出程序。

        “强制继续”意味着即使用户在启动完成前就忽略问题，也照常把控制权交回，
        由用户自己决定下一步，而不是替用户结束进程。
        """
        self.window_manager.close_problem_report()
        if self._startup_state is StartupState.RUNNING:
            logger.warning("Continuing after an unrecovered problem")
        else:
            logger.warning(
                "Continuing after an unrecovered problem before startup completed ({})",
                self._startup_state.name,
            )

    def _save_config_on_exit(self) -> None:
        # 安全模式同样会读取配置，退出时照常保存用户本次的修改。
        self.configs.save()

    def _notify_safe_mode(self) -> None:
        try:
            self._notification.dispatch(
                NotificationData(
                    provider_id="com.classwidgets.safemode",
                    level=NotificationLevel.WARNING,
                    title=QCoreApplication.translate("AppCentral", "Safe mode"),
                    message=QCoreApplication.translate(
                        "AppCentral",
                        "Class Widgets started in safe mode. Third-party plugins and themes were skipped; your settings and schedule are used as usual.",
                    ),
                    duration=0,
                    silent=True,
                )
            )
        except Exception:
            logger.exception("Failed to notify about safe mode")
