from pathlib import Path

from loguru import logger
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QRegion

from src.core import QML_PATH
from src.core.storage.directories import CW_PATH
from src.core.themes.interceptor import ThemeUrlInterceptor
from src.core.themes.manager import DEFAULT_THEME_ID
from src.core.windows.windows import ReleasableWindow


# 动态注入的 QML：把主窗口挂成 layer-shell Top 层（Linux/Wayland 桌面小组件待遇）。
# 模块缺失（未装 layer-shell-qt / 非 Linux）时组件创建失败，静默回退普通窗口。
_LAYER_ATTACH_QML = """
import QtQml
import org.kde.layershell 1.0 as LayerShell

QtObject {
    property var target: null

    function apply() {
        if (!target)
            return "no target"
        try {
            // Top 层：所有工作区可见、压在普通窗口上面、不可被 Super 拖动
            target.LayerShell.Window.scope = "class-widgets"
            target.LayerShell.Window.layer = LayerShell.Window.LayerTop
            target.LayerShell.Window.exclusionZone = -1
            target.LayerShell.Window.anchors = (LayerShell.Window.AnchorLeft
                | LayerShell.Window.AnchorRight
                | LayerShell.Window.AnchorTop
                | LayerShell.Window.AnchorBottom)
        } catch (e) {
            return "js error: " + e
        }
        return "ok"
    }
}
"""


class WidgetsWindow(ReleasableWindow, QObject):
    themeReadyToReload = Signal()
    qmlReady = Signal()
    themeLoadFailed = Signal(str)

    def __init__(self, app_central: QObject):
        super().__init__(app_central)
        self.app_central = app_central
        self.accepts_input = True
        self._theme_reloading = False

        self.engine.addImportPath(CW_PATH)
        # 允许发现系统 QML 模块（org.kde.layershell 等），不存在则忽略
        try:
            from pathlib import Path as _P
            if _P("/usr/lib/qt6/qml").is_dir():
                self.engine.addImportPath("/usr/lib/qt6/qml")
        except Exception:
            pass
        self.qml_main_path = Path(QML_PATH / "MainInterface.qml")
        self.interactive_rect = QRegion()
        self._mask_update_pending = False
        self._mask_fallback_retries = 0
        self._qml_ready = False

        # 初始化主题拦截器
        self.interceptor = ThemeUrlInterceptor(self)
        self.engine.setUrlInterceptor(self.interceptor)

        self.engine.objectCreated.connect(self.on_qml_ready, type=Qt.ConnectionType.QueuedConnection)
        self.engine.warnings.connect(self._on_qml_warnings)

        self.app_central.wake_controller.activeChanged.connect(self._on_wake_active_changed)
        self.app_central.wake_controller.fullyHideChanged.connect(self._on_fully_hide_changed)

    def _start_listening(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_mouse_state)
        self.timer.start(33)  # 大约每秒30帧检测一次

    def run(self):
        """启动widgets窗口"""
        self.app_central.widgets_model.load_config()
        # Connect before the first load so an invalid startup theme can be
        # replaced immediately when the failure handler selects the default.
        self.app_central.theme_manager.themeChanged.connect(self.on_theme_changed)
        self._load_with_theme()

    def release(self):
        if self.is_released:
            return

        timer = getattr(self, "timer", None)
        if timer:
            timer.stop()
        try:
            self.app_central.theme_manager.themeChanged.disconnect(self.on_theme_changed)
        except (RuntimeError, TypeError):
            logger.debug("Theme changed signal was not connected")
        try:
            self.app_central.wake_controller.activeChanged.disconnect(self._on_wake_active_changed)
        except (RuntimeError, TypeError):
            logger.debug("Wake state signal was not connected")
        try:
            self.app_central.wake_controller.fullyHideChanged.disconnect(self._on_fully_hide_changed)
        except (RuntimeError, TypeError):
            logger.debug("Fully hide signal was not connected")
        super().release()

    def _load_with_theme(self):
        """加载QML并应用主题"""
        # 确保 src/qml 在导入路径中，以便能找到 ClassWidgets 模块
        self.engine.addImportPath(str(QML_PATH))

        current_theme_id = self.app_central.theme_manager.currentTheme
        if current_theme_id:
            # 验证主题是否存在
            if not self.app_central.theme_manager.isThemePathValid(current_theme_id):
                logger.error(f"Current theme '{current_theme_id}' path is invalid during initial load")
                logger.info(f"Falling back to default theme: {DEFAULT_THEME_ID}")
                # 切换到默认主题
                self.app_central.theme_manager.themeChange(DEFAULT_THEME_ID)
                current_theme_id = self.app_central.theme_manager.currentTheme

            current_theme_path = self.app_central.theme_manager.getThemePath(current_theme_id)
            if current_theme_path:
                logger.info(f"Setting theme interceptor path: {current_theme_path}")
                self.interceptor.set_theme(current_theme_path)
            else:
                logger.warning(f"Theme path is empty for theme: {current_theme_id}")
        else:
            logger.warning("No current theme ID set")

        self.load(self.qml_main_path)

        self._start_listening()

    @property
    def is_qml_ready(self) -> bool:
        return self._qml_ready

    def on_theme_changed(self):
        """主题变更时重新加载界面"""
        if self._theme_reloading:
            logger.info("Theme reload in progress, skipping")
            return

        self._theme_reloading = True
        logger.info("Theme changed, starting reload process")

        current_theme_id = self.app_central.theme_manager.currentTheme

        if not self.app_central.theme_manager.isThemePathValid(current_theme_id):
            logger.error(f"Theme '{current_theme_id}' path is invalid during theme change")
            logger.info(f"Falling back to default theme: {DEFAULT_THEME_ID}")
            self.app_central.theme_manager.themeChange(DEFAULT_THEME_ID)
            current_theme_id = self.app_central.theme_manager.currentTheme

        if current_theme_id:
            current_theme_path = self.app_central.theme_manager.getThemePath(current_theme_id)
            if current_theme_path:
                logger.info(f"Updating theme interceptor path: {current_theme_path}")
                self.interceptor.set_theme(current_theme_path)
            else:
                logger.warning(f"Theme path is empty for theme: {current_theme_id}")
                self.interceptor.set_theme(None)
        else:
            logger.warning("No current theme ID set during theme change")
            self.interceptor.set_theme(None)

        # Do not collect QML garbage from inside a Loader warning/object
        # creation callback. On some Qt versions this blocks the GUI thread
        # while the failing component is still being torn down.
        QTimer.singleShot(0, self._finish_theme_reload)

    def _finish_theme_reload(self):
        # Theme components are resolved by QML's type cache. Clear it before
        # recreating the theme-owned Loader contents. The widget reload is
        # intentionally deferred until the theme Loader reports Ready.
        try:
            self.engine.clearComponentCache()
            self.app_central.theme_manager.themeReadyToReload.emit()
        except Exception:
            logger.exception("Theme component reload failed")
            self.abort_theme_reload()
            return
        logger.info("Theme component cache cleared; waiting for theme readiness")


    def _trigger_widget_reload(self):
        """触发 widgets 重新加载"""
        logger.info("Triggering widget reload")
        self.app_central.theme_manager.widgetsReadyToReload.emit()

    def confirm_theme_load_ready(self):
        """Release the theme reload gate after a theme component is Ready."""
        if not self._theme_reloading:
            return

        self._trigger_widget_reload()
        self._theme_reloading = False
        logger.info("Theme component is ready; widget reload signal sent")

    def abort_theme_reload(self):
        """Allow the recovery path to select and load the fallback theme."""
        if self._theme_reloading:
            self._theme_reloading = False
            logger.info("Theme reload aborted; waiting for fallback theme")

    def on_qml_ready(self, obj, obj_url):
        if Path(obj_url.toLocalFile()).resolve() != self.qml_main_path.resolve():
            return

        if obj is None:
            failed_theme = self.app_central.theme_manager.currentTheme
            logger.error(f"Main QML Load Failed for theme '{failed_theme}'")
            self._apply_empty_mask()
            self._qml_ready = False
            self.abort_theme_reload()
            self.themeLoadFailed.emit(failed_theme)
            return

        if self._qml_ready:
            return

        widgets_loader = obj.findChild(QObject, "widgetsLoader")
        if widgets_loader:
            widgets_loader.geometryChanged.connect(self.schedule_mask_update)
            widgets_loader.contentGeometryChanged.connect(self.schedule_mask_update)

            # 连接浮窗容器的几何变化信号
            floating_container = obj.findChild(QObject, "floatingWidgetContainer")
            if floating_container:
                floating_container.geometryChanged.connect(self.schedule_mask_update)
                logger.info("Floating widget container connected for mask updates")

            self._try_attach_layer_shell()
            self.schedule_mask_update()
            self._qml_ready = True
            self.qmlReady.emit()
            return
        logger.error("'widgetsLoader' object has not found'")
        self._apply_empty_mask()
        self.abort_theme_reload()
        self.themeLoadFailed.emit(self.app_central.theme_manager.currentTheme)

    def _on_qml_warnings(self, warnings):
        """Log QML warnings without treating runtime diagnostics as load failures.

        Qt reports binding loops and non-bindable-property notices through the
        same warnings channel as component errors. The main QML object and
        Loader status are the authoritative signals for a failed theme load;
        warnings alone are not.
        """
        theme_path = self.app_central.theme_manager.getThemePath(
            self.app_central.theme_manager.currentTheme
        )
        if not theme_path:
            return

        theme_root = Path(theme_path).resolve()
        for warning in warnings:
            source_path = Path(warning.url().toLocalFile()).resolve()
            try:
                source_path.relative_to(theme_root)
            except ValueError:
                continue

            description = warning.description()
            logger.warning("Theme QML warning at {}: {}", source_path, description)

    def _try_attach_layer_shell(self):
        """Linux/Wayland：把主窗口挂成 layer-shell Top 层。

        依赖 layer-shell-qt 提供 org.kde.layershell QML 模块；不可用时静默
        回退，窗口保持普通 xdg（浮动 + mask 穿透方案）。
        """
        import sys as _sys

        if not _sys.platform.startswith("linux"):
            return False
        if not self.root_window:
            return False

        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtQml import QQmlComponent
        except ImportError:
            return False

        comp = QQmlComponent(self.engine)
        comp.setData(_LAYER_ATTACH_QML.encode("utf-8"), QUrl("cw-layer-attach.qml"))
        if comp.isError():
            for err in comp.errors():
                logger.info("layer-shell QML unavailable: {}", err.toString())
            return False

        obj = comp.create()
        if obj is None:
            logger.info("layer-shell attach object creation failed")
            return False

        # 保持引用，避免附件对象被回收
        self._layer_attach = obj
        obj.setProperty("target", self.root_window)
        status = obj.apply()
        logger.info("layer-shell attach status: {}", status)
        # xdg -> layer-shell 需要真正销毁平台表面后重建，
        # hide/show 只会 unmap，PlatformSurface 事件不触发，integration 不会换
        self.root_window.destroy()
        self.root_window.show()
        self.schedule_mask_update()
        logger.info("main window attached to layer-shell Top layer")
        return True

    def _apply_empty_mask(self):
        """Keep a failed or incomplete QML load from exposing the full window."""
        self.interactive_rect = QRegion()
        if self.root_window:
            self.root_window.setMask(QRegion(QRect(0, 0, 1, 1)))

    def schedule_mask_update(self):
        if self._mask_update_pending:
            return

        self._mask_update_pending = True
        QTimer.singleShot(0, self.update_mask)

    def _on_wake_active_changed(self):
        if self.root_window and self.app_central.wake_controller.active:
            # 唤醒时清除悬停穿透状态，保证灰背景与小部件都能接收输入。
            self.root_window.setProperty("mouseHovered", False)
            self.accepts_input = True
        self.schedule_mask_update()

    def _on_fully_hide_changed(self, _hidden: bool):
        self.schedule_mask_update()

    # 裁剪窗口
    def update_mask(self):
        self._mask_update_pending = False
        if not self.root_window:
            return

        mask = QRegion()
        widgets_loader = self.root_window.findChild(QObject, "widgetsLoader")
        if not widgets_loader:
            # An empty region clears the native mask and makes this full-screen
            # transparent window cover the entire desktop while QML is loading.
            self._apply_empty_mask()
            return

        menu_show = widgets_loader.property("menuVisible") or False
        edit_mode = widgets_loader.property("editMode") or False
        wake_active = bool(self.app_central.wake_controller.active)
        if menu_show or edit_mode:
            if not wake_active:
                self.interactive_rect = QRegion()
            self.root_window.setMask(QRegion())
            return

        # 全部隐藏且未唤醒：直接收成最小区域，避免空跑 QML 树遍历与兜底重试。
        if not wake_active and self.app_central.configs.interactions.fully_hide:
            self._mask_fallback_retries = 0
            self._apply_empty_mask()
            return

        # 小组件在 WidgetsLayout（水平 ListView）中。ListView 会把 delegate 挂到自己的
        # contentItem 下，层级不固定，因此递归搜查承载小组件内容的 WidgetLoader。
        # 用 loader 的实际场景矩形（mapRectToScene）而不是外层 delegate 的宽度：
        # 入场动画期间 delegate 宽度随 growFactor 收缩，而可见组件仍按缩放渲染并可能溢出
        # delegate 边界，只有 loader 的映射矩形能准确对齐视觉位置。
        widgets_layout = widgets_loader.findChild(QObject, "widgetsFlow")
        found = False
        if widgets_layout:
            def visit(item):
                for child in item.childItems():
                    if child.objectName() == "widgetLoader":
                        if child.width() <= 0 or child.height() <= 0 or not child.isVisible():
                            continue
                        scene_rect = child.mapRectToScene(
                            QRectF(0.0, 0.0, child.width(), child.height())
                        )
                        rect = scene_rect.toAlignedRect()
                        yield rect
                    else:
                        yield from visit(child)

            for rect in visit(widgets_layout):
                found = True
                mask = mask.united(QRegion(rect))

            # 兜底：若遍历未找到任何 delegate（例如 QML 层级变动），
            # 退化为使用容器自身几何。否则 mask 会是空的，
            # 窗口整体穿透输入，小组件点击（如点击隐藏）会完全失效。
            if not found:
                layout_w = int(widgets_layout.width())
                layout_h = int(widgets_layout.height())
                if layout_w > 0 and layout_h > 0:
                    mask = mask.united(QRegion(QRect(
                        int(widgets_layout.mapToScene(QPointF(0.0, 0.0)).x()),
                        int(widgets_layout.mapToScene(QPointF(0.0, 0.0)).y()),
                        layout_w,
                        layout_h,
                    )))
                # 小组件容器刚从隐藏恢复时，子项的 isVisible 可能尚未刷新，
                # 导致本轮只拿到兜底矩形；稍后重算，直到拿到真实 delegate 几何。
                if self._mask_fallback_retries < 20:
                    self._mask_fallback_retries += 1
                    QTimer.singleShot(50, self.update_mask)

        if found:
            self._mask_fallback_retries = 0

        # 浮窗区域加入 mask
        floating_container = self.root_window.findChild(QObject, "floatingWidgetContainer")
        # 非浮窗模式下容器不可见，因此不会扩大透明窗口的可交互区域。
        if floating_container and floating_container.isVisible():
            fw_x = int(floating_container.x())
            fw_y = int(floating_container.y())
            fw_scale = float(floating_container.property("scale") or 1.0)
            fw_w = int(floating_container.width() * fw_scale)
            fw_h = int(floating_container.height() * fw_scale)
            if fw_w > 0 and fw_h > 0:
                rect = QRect(fw_x, fw_y, fw_w, fw_h)
                mask = mask.united(QRegion(rect))

        if wake_active:
            # 唤醒时窗口整体不裁剪，但记录小组件区域供 QML 判断点击是否落在组件上。
            self.interactive_rect = mask
            self.root_window.setMask(QRegion())
            return

        self.interactive_rect = mask

        # Wayland 的 input region 一旦带负坐标，niri 会整块忽略（视为全屏可点）。
        # 组件滑出窗口边缘（隐藏交互）时 mask 会越界，这里统一裁剪回窗口内。
        if self.root_window:
            bounds = QRect(
                0, 0,
                int(self.root_window.width()),
                int(self.root_window.height()),
            )
            clipped = mask.intersected(QRegion(bounds))
            if not clipped.isEmpty():
                mask = clipped

        if mask.isEmpty():
            # setMask(QRegion()) clears the native mask, which makes the
            # full-screen transparent window cover the entire desktop. Keep a
            # minimal non-empty mask until a widget has a valid geometry.
            mask = QRegion(QRect(0, 0, 1, 1))
        self.root_window.setMask(mask)

    def is_point_over_widget(self, x: int, y: int) -> bool:
        """判断窗口坐标是否落在小组件（或浮窗）的实际可见区域内。"""
        if not self.app_central.wake_controller.active or not self.root_window:
            return False
        # update_mask 在唤醒时已按 loader 实际几何计算 interactive_rect
        return self.interactive_rect.contains(QPoint(int(x), int(y)))

    def update_mouse_state(self):
        if self.app_central.wake_controller.active:
            return
        if not self.interactive_rect:
            return  # 没有 mask 就不处理
        if not self.app_central.configs.interactions.hover_fade:
            return  # 配置文件

        global_pos = QCursor.pos()
        local_pos = self.root_window.mapFromGlobal(global_pos)

        in_mask = self.interactive_rect.contains(local_pos)

        if in_mask and not self.accepts_input:
            self.root_window.setProperty(
                "mouseHovered",
                True
            )
            self.accepts_input = True

            # 鼠标不在有效区域
        elif not in_mask and self.accepts_input:
            self.root_window.setProperty(
                "mouseHovered",
                False
            )
            self.accepts_input = False
