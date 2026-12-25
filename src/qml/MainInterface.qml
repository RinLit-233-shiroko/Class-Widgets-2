import QtQuick
import QtQuick.Controls
import QtQuick as QQ
import QtQuick.Controls as QQC
import QtQuick.Layouts
import QtQuick.Window as QQW
import RinUI
import ClassWidgets.Components
import ClassWidgets.Windows

QQW.Window {
    id: root
    // On Wayland the window is shown by WidgetsWindow after deciding whether a
    // wlr-layer-shell surface can be used (falling back to a normal xdg window).
    visible: Qt.platform.pluginName !== "wayland"
    // 动态判断平台
    flags: {
        let result = Qt.FramelessWindowHint | Qt.Window | Qt.WindowStaysOnTopHint;

        if (Qt.platform.os === "osx" || Qt.platform.os === "macos") {  // 修复macOS窗口问题
            return result;
        } else {
            // Windows：小组件页面不会被alt+tab截获
            return  Qt.Tool | result;
        }
    }
    color: "transparent"

    property string screenName: Configs.data.preferences.display || Qt.application.screens[0].name
    property var screen: {
        for (let s of Qt.application.screens) {
            if (s.name === screenName)
                return s
        }
        return Qt.application.screens[0]
    }

    x: screen.virtualX + ((screen.width - width) / 2)  || 0
    y: screen.virtualY + ((screen.height - height) / 2) || 0
    width: screen.width
    // 少 1px，避免被 Windows 判定为全屏窗口而遮挡任务栏
    height: Math.max(0, screen.height - 1)

    property bool initialized: false
    property bool layerShellActive: false
    property alias editMode: widgetsLoader.editMode
    property bool mouseHovered: false
    property bool wakeActive: AppCentral.wake.active
    property bool wakeClosing: AppCentral.wake.closing
    property bool fullyHidden: Configs.data.interactions.fully_hide === true
    property bool isFloatingMode: Configs.data.interactions.hide.state
        && (Configs.data.interactions.tapped_action === "floating_widget"
            || Configs.data.interactions.hide.action === "floating_widget")
        && !fullyHidden && !wakeActive

    onLayerShellActiveChanged: updateLayer()

    onMouseHoveredChanged: {
        // Wayland surfaces/masks are not compatible with recreating the window
        // through flag changes; opacity still reacts to mouseHovered.
        if (Qt.platform.pluginName === "wayland")
            return
        root.flags = mouseHovered
            ? root.flags | Qt.WindowTransparentForInput
            : root.flags & ~Qt.WindowTransparentForInput
    }

    //background
    Rectangle {
        id: background
        anchors.fill: parent
        visible: editMode || wakeActive
        color: "black"
        opacity: editMode ? 0.25 : (wakeActive ? (wakeClosing ? 0 : 0.15) : 0)
        Behavior on opacity {
            NumberAnimation {
                duration: 200
                easing.type: Easing.InOutQuad
            }
        }
    }

    Shortcut {
        sequences: ["Esc"]
        enabled: root.wakeActive && !root.wakeClosing
        autoRepeat: false
        onActivated: AppCentral.wake.exit()
    }

    Timer {
        id: initalizeTimer
        interval: 300
        running: true
        repeat: false
        onTriggered: root.initialized = true
    }

    Connections {
        target: AppCentral
        function onTogglePanel(pos) {
            trayPanel.raise()
        }
    }

    Connections {
        target: AppCentral.wake
        function onActiveChanged() {
            root.updateLayer()
            if (AppCentral.wake.active) {
                root.raise()
                root.requestActivate()
            }
        }
    }

    Watermark {
        x: widgetsLoader.x
        y: widgetsLoader.y + widgetsLoader.height / 3
        opacity: 0.2
        color: "gray"
        z: 999
    }

    WidgetsContainer {
        id: widgetsLoader
        objectName: "widgetsLoader"
        // 编辑按钮位于容器外层，必须高于 Watermark，避免被其覆盖
        z: editMode ? 1000 : 0

        // 坐标控制迁移到WidgetsContainer

        // 鼠标悬浮隐藏
        opacity: wakeActive ? ((wakeClosing && fullyHidden) ? 0 : 1)
            : mouseHovered ? 0.25
            : editMode ? 1
            : hide ? 0.75 : 1

        onWidgetTapped: {
            // 唤醒期间是临时查看状态，点击小组件不改写隐藏或迷你模式配置
            if (root.wakeActive)
                return
            // 点击小组件：根据 tapped_action 决定隐藏或切换迷你模式
            if (Configs.data.interactions.tapped_action === "mini_mode") {
                if (!Configs.isKeyLocked("preferences.mini_mode"))
                    Configs.set("preferences.mini_mode", !Configs.data.preferences.mini_mode)
            } else if (!Configs.isKeyLocked("interactions.hide.state")) {
                Configs.set("interactions.hide.state", !Configs.data.interactions.hide.state)
            }
        }

        TapHandler {
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchScreen | PointerDevice.TouchPad
            enabled: root.menuVisible
            onTapped: widgetsLoader.menuVisible = false
        }

        signal geometryChanged()
        onXChanged: geometryChanged()
        onYChanged: geometryChanged()
        onWidthChanged: geometryChanged()
        onHeightChanged: geometryChanged()
        onEditModeChanged: geometryChanged()
        onMenuVisibleChanged: geometryChanged()
        onContentGeometryChanged: geometryChanged()
    }

    FloatingWidgetContainer {
        id: floatingWidgetContainer
        floatingMode: root.isFloatingMode
        screenWidth: root.width
        screenHeight: root.height

        onClicked: {
            if (!Configs.isKeyLocked("interactions.hide.state"))
                Configs.set("interactions.hide.state", false)
        }
    }

    // 唤醒时点击灰色空白处退出；落在小组件上的按下事件交还给下层小组件处理。
    MouseArea {
        id: wakeDismissArea
        anchors.fill: parent
        z: 2000
        visible: root.wakeActive && !root.wakeClosing && !root.editMode
        acceptedButtons: Qt.LeftButton
        onPressed: (mouse) => {
            if (AppCentral.wake.isPointOverWidget(mouse.x, mouse.y))
                mouse.accepted = false
        }
        onClicked: AppCentral.wake.exit()
    }

    TrayPanel {
        id: trayPanel
    }

    Component.onCompleted: {
        updateLayer()
        // 应用当前主题的主题色
        var currentTheme = CWThemeManager.getThemeById(CWThemeManager.currentTheme)
        if (currentTheme && currentTheme.color) {
            // Theme.setThemeColor(currentTheme.color)
        } else {
            // origin #5CDCFF; 因为RinUI自带在暗色模式中的主题色补偿（这不夸夸（bushi），所以这里改成了更深的色调
            Theme.setThemeColor("#4099b2")
        }
    }


    Connections {
        target: Configs
        function onDataChanged() {
            updateLayer()
        }
    }

    Connections {
        target: CWThemeManager
        function onThemeChanged() {
            // 主题切换时应用主题色
            var currentTheme = CWThemeManager.getThemeById(CWThemeManager.currentTheme)
            if (currentTheme && currentTheme.color) {
                Theme.setThemeColor(currentTheme.color)
            }
        }
    }

    function updateLayer() {
        // The native layer-shell integration owns stacking on Wayland.
        if (root.layerShellActive)
            return
        if (AppCentral.wake.active) {
            root.flags &= ~Qt.WindowStaysOnBottomHint
            root.flags |= Qt.WindowStaysOnTopHint
            return
        }
        switch (Configs.data.preferences.widgets_layer) {
            case "top":
                root.flags &= ~Qt.WindowStaysOnBottomHint
                root.flags |= Qt.WindowStaysOnTopHint
                break
            case "bottom":
                root.flags &= ~Qt.WindowStaysOnTopHint
                root.flags |= Qt.WindowStaysOnBottomHint
                break
            case "normal":
                root.flags &= ~(Qt.WindowStaysOnTopHint | Qt.WindowStaysOnBottomHint)
                break
        }
    }
}
