import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import RinUI
import ClassWidgets.Components


Window {
    id: panel
    title: qsTr("Quick Access Panel")
    // title: Configs.data.app.version
    width: 375
    // 安全模式提示条要占一行常驻空间，面板相应加高，避免挤压快捷方式区域。
    height: AppCentral.safeMode ? 540 : 475
    minimumWidth: 375
    minimumHeight: AppCentral.safeMode ? 540 : 475
    minimizeVisible: false
    maximizeVisible: false

    // Linux 上托盘面板应当作为弹出窗口浮动显示：X11 下绕过窗口管理器避免被平铺；
    // Wayland（如 niri）会将固定尺寸的窗口自动浮出。其他平台保持原有行为。
    readonly property bool linuxWaylandFloating: Qt.platform.os === "linux"
        && Qt.platform.pluginName === "wayland"
    // GNOME 顶栏属于原生 Wayland surface，指针悬停在托盘上时 XWayland 中的
    // QCursor.pos() 会停留在上一次经过 X11/XWayland 窗口的位置，导致面板位置
    // 不稳定。此时改为固定锚定在顶栏右侧下方，既稳定又紧邻托盘区域。
    readonly property bool trayAnchoredToGnomePanel: Qt.platform.os === "linux"
        && UtilsBackend.gnomeSession
        && UtilsBackend.xwaylandSession
    maximumWidth: linuxWaylandFloating ? 375 : 16777215
    maximumHeight: linuxWaylandFloating ? (AppCentral.safeMode ? 540 : 475) : 16777215
    flags: {
        if (Qt.platform.os !== "linux")
            return Qt.Window
        let result = Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        if (Qt.platform.pluginName !== "wayland")
            result |= Qt.X11BypassWindowManagerHint
        return result
    }

    onActiveChanged: {
        if (!active && Qt.application.active !== true) {
            hide()
        }
    }

    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        // width: 375
        width: parent.width + 8
        height: parent.height - bottomRow.height - 10
        color: Theme.currentTheme.colors.layerColor
        border.color: Theme.currentTheme.colors.cardBorderColor
        border.width: 1
    }

    ColumnLayout {
        anchors {
            left: parent.left
            right: parent.right
            top: parent.top
            bottom: bottomRow.top
        }
        // anchors.fill: parent
        anchors.margins: 14
        anchors.bottomMargin: 22
        spacing: 8

        // 安全模式
        SafeModeNotice {
            Layout.fillWidth: true
        }

        RowLayout {
            Layout.margins: 4
            spacing: 8

            Image {
                mipmap: true
                source: PathManager.assets("images/logo.png")
                Layout.preferredWidth: 32
                Layout.preferredHeight: 32
            }

            Text {
                typography: Typography.BodyLarge
                text: "Class Widgets"
            }

            Item { Layout.fillWidth: true }

            Hyperlink {
                icon.name: "ic_fluent_star_emphasis_20_regular"
                text: qsTr("What's New")
                onClicked: {
                    WindowManager.openWhatsNew()
                    panel.hide()
                }
            }
        }

        TrayShortcuts {
            Layout.fillWidth: true
            Layout.fillHeight: true
            panelWidth: panel.width
            onShortcutTriggered: panel.hide()
        }

        ColumnLayout {
            Layout.fillWidth: true

            Text {
                typography: Typography.BodyStrong
                text: qsTr("Switch your schedule")
            }

            ListView {
                id: scheduleList
                Layout.fillWidth: true
                Layout.preferredHeight: 72
                spacing: 8
                orientation: ListView.Horizontal
                model: AppCentral.scheduleManager.schedules()

                delegate: ScheduleCard {
                    width: 200
                    filename: modelData.name
                    selected: AppCentral.scheduleManager.currentScheduleName === modelData.name
                    iconVisible: false
                    actionEnabled: false
                    onClicked: AppCentral.scheduleManager.load(modelData.name)
                    onSelectedChanged: {
                        if (selected) {
                            scheduleList.positionViewAtIndex(index, ListView.Center)
                        }
                    }
                }

                ScrollBar.horizontal: ScrollBar { }
            }
        }

        // Item { Layout.fillHeight: true }
    }

    RowLayout {
        id: bottomRow
        anchors.right: parent.right
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.margins: 4
        spacing: 0

        ToolButton {
            flat: true
            icon.name: "ic_fluent_developer_board_search_20_regular"
            enabled: Configs.data.app.debug_mode
            onClicked: {
                panel.hide()
                AppCentral.openDebugger()
            }
            ToolTip { text: qsTr("Debugger"); visible: parent.hovered }
        }

        Item {
            Layout.fillWidth: true
        }

        ToolButton {
            flat: true
            icon.name: "ic_fluent_arrow_counterclockwise_20_regular"
            onClicked: AppCentral.restart()
            visible: !AppCentral.restartRequired
            ToolTip { text: qsTr("Restart"); visible: parent.hovered }
        }

        Button {
            flat: true
            icon.name: "ic_fluent_arrow_counterclockwise_20_regular"
            onClicked: AppCentral.restart()
            visible: AppCentral.restartRequired
            text: qsTr("Restart required")
        }

        ToolButton {
            flat: true
            icon.name: "ic_fluent_arrow_exit_20_regular"
            onClicked: AppCentral.quit()
            ToolTip { text: qsTr("Exit"); visible: parent.hovered }
        }
    }

    RescheduleDayDialog {
        id: rescheduleDayDialog
        title: qsTr("Reschedule Day")
        width: panel.width * 0.85

        ButtonGroup {
            id: buttonGroup
            exclusive: true
        }
    }

    Connections {
        target: AppCentral

        function onTrayShortcutRequested(shortcutId) {
            if (shortcutId === "com.classwidgets.reschedule-day") {
                rescheduleDayDialog.open()
            }
        }

        function onTogglePanel(pos) {
            const margin = 8
            let x
            let y

            if (panel.trayAnchoredToGnomePanel) {
                const topInset = Math.max(0, Screen.height - Screen.desktopAvailableHeight)
                x = Screen.virtualX + Screen.width - panel.width - margin
                y = Screen.virtualY + topInset + margin
            } else {
                const offsetY = 30
                x = pos.x - panel.width / 2
                y = pos.y + offsetY

                if (y + panel.height > Screen.virtualY + Screen.height) {
                    y = pos.y - panel.height - offsetY
                }
                if (y < Screen.virtualY) {
                    y = Screen.virtualY
                }
                const maxX = Screen.virtualX + Screen.width - panel.width
                if (x > maxX)
                    x = maxX
                if (x < Screen.virtualX)
                    x = Screen.virtualX
            }

            panel.x = Math.round(x)
            panel.y = Math.round(y)
            panel.visible = true
            panel.raise()
            panel.requestActivate()
        }
    }
}
