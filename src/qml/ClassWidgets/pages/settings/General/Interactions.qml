import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import RinUI
import Qt5Compat.GraphicalEffects
import ClassWidgets.Components


FluentPage {
    id: root
    title: qsTr("Interactions & Actions")

    function hidePreviewSource(name) {
        return PathManager.images("tutorial/" + name + (Theme.isDark() ? "-dark.png" : "-light.png"))
    }

    // ---- “不自动隐藏的课程”（在弹窗中勾选，按课程名称全局生效） ----
    // Configs.data 里的列表在 QML 侧不一定是 JS 数组（Array.isArray 为 false），
    // 需按“类数组”安全展开；读取 Configs.data 也让计数随配置变更刷新。
    readonly property int exemptCount: {
        const a = Configs.data.interactions.hide.no_hide_subjects
        if (Array.isArray(a)) return a.length
        let count = 0
        if (a && typeof a.length === "number") {
            for (let i = 0; i < a.length; i++) {
                if (String(a[i] || "").trim()) count++
            }
        }
        return count
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text {
            typography: Typography.BodyStrong
            text: qsTr("Widgets")
        }

        SettingExpander {
            Layout.fillWidth: true
            icon.name: "ic_fluent_tap_single_20_regular"
            title: qsTr("Tap Action")
            description: qsTr("Choose whether tapping a widget hides it, switches to mini mode, or opens a floating widget")
            expanded: true

            action: Switch {
                id: tapToHideSwitch
                enabled: !Configs.isKeyLocked("interactions.hide.clicked") && !hoverFadeSwitch.checked
                onCheckedChanged: Configs.set("interactions.hide.clicked", checked)
                Component.onCompleted: checked = Configs.data.interactions.hide.clicked
            }

            ButtonGroup {
                id: hideModeGroup
            }

            SettingItem {
                enabled: tapToHideSwitch.checked && !hoverFadeSwitch.checked
                RowLayout {
                    // Layout.fillWidth: true
                    spacing: 12

                    Repeater {
                        model: [
                            {
                                "name": qsTr("Hide"),
                                "value": "hide",
                                "preview": "hide_default"
                            },
                            {
                                "name": qsTr("Mini Mode"),
                                "value": "mini_mode",
                                "preview": "hide_mini"
                            },
                            {
                                "name": qsTr("Floating Widget"),
                                "value": "floating_widget",
                                "preview": "hide_floating"
                            }
                        ]

                        delegate: ColumnLayout {
                            // Layout.fillWidth: true
                            spacing: 4

                            Image {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 128
                                source: root.hidePreviewSource(modelData.preview)
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                            }

                            RadioButton {
                                Layout.alignment: Qt.AlignHCenter
                                text: modelData.name
                                checked: Configs.data.interactions.tapped_action === modelData.value
                                enabled: !Configs.isKeyLocked("interactions.tapped_action")
                                ButtonGroup.group: hideModeGroup
                                onClicked: Configs.set("interactions.tapped_action", modelData.value)
                            }
                        }
                    }
                }
            }
        }

        SettingCard {
            Layout.fillWidth: true
            title: qsTr("Hover fade")
            description: qsTr(
                "Hover to make the widget transparent and let clicks go through, move away to bring it back"
            )
            icon.name: "ic_fluent_cursor_20_regular"

            Switch {
                id: hoverFadeSwitch
                enabled: !Configs.isKeyLocked("interactions.hover_fade")
                onCheckedChanged: Configs.set("interactions.hover_fade", checked)
                Component.onCompleted: checked = Configs.data.interactions.hover_fade
            }
        }

        SettingExpander {
            Layout.fillWidth: true
            icon.name: "ic_fluent_tap_single_20_regular"
            title: qsTr("Wake widgets")
            description: qsTr("Temporarily bring widgets to the front over a dimmed background when they are pinned to the bottom or completely hidden")
            expanded: wakeEnabled.checked

            action: RowLayout {
                spacing: 12

                ComboBox {
                    id: wakeTrigger
                    property bool initialized: false
                    Layout.preferredWidth: 140
                    model: ListModel {
                        ListElement { text: qsTr("Click tray icon"); value: "tray_click" }
                        ListElement { text: qsTr("Shortcut key"); value: "hotkey" }
                        ListElement { text: qsTr("Both"); value: "both" }
                    }
                    textRole: "text"
                    valueRole: "value"
                    enabled: wakeEnabled.checked && !Configs.isKeyLocked("interactions.wake.trigger")
                    onCurrentValueChanged: {
                        if (initialized && currentValue !== undefined)
                            Configs.set("interactions.wake.trigger", currentValue)
                    }
                    Component.onCompleted: {
                        currentIndex = indexOfValue(Configs.data.interactions.wake.trigger)
                        initialized = true
                    }
                }

                Switch {
                    id: wakeEnabled
                    enabled: !Configs.isKeyLocked("interactions.wake.enabled")
                    onCheckedChanged: Configs.set("interactions.wake.enabled", checked)
                    Component.onCompleted: checked = Configs.data.interactions.wake.enabled
                }
            }

            SettingItem {
                enabled: wakeEnabled.checked
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Shortcut key")
                        opacity: wakeTrigger.currentValue === "tray_click" ? 0.5 : 1
                    }

                    ShortcutRecorder {
                        Layout.preferredWidth: 220
                        Layout.preferredHeight: 34
                        value: Configs.data.interactions.wake.hotkey
                        enabled: wakeTrigger.currentValue !== "tray_click"
                            && !Configs.isKeyLocked("interactions.wake.hotkey")
                        onRecordingChanged: AppCentral.wake.setRecording(recording)
                        onShortcutRecorded: (shortcut) => Configs.set("interactions.wake.hotkey", shortcut)
                        Component.onDestruction: AppCentral.wake.setRecording(false)
                    }
                }
            }

            SettingItem {
                visible: wakeEnabled.checked
                    && wakeTrigger.currentValue !== "tray_click"
                    && (AppCentral.wake.hotkeyError.length > 0 || Qt.platform.os === "osx")

                InfoBar {
                    Layout.fillWidth: true
                    closable: false
                    severity: AppCentral.wake.hotkeyError.length > 0 ? Severity.Warning : Severity.Info
                    title: AppCentral.wake.hotkeyError.length > 0
                        ? qsTr("Global shortcut unavailable")
                        : qsTr("Permission required on macOS")
                    text: {
                        switch (AppCentral.wake.hotkeyError) {
                            case "wayland":
                                return qsTr("Wayland does not support global hotkeys. Please use tray click, enable X Compatible Mode in General settings, or switch to an X11 session.")
                            case "missing_dependency":
                                return qsTr("The pynput dependency is missing or cannot be loaded in this environment.")
                            case "invalid_hotkey":
                                return qsTr("The current shortcut format is not supported.")
                            case "listener_stopped":
                                return qsTr("The global hotkey listener stopped unexpectedly. Check system permissions and try again.")
                            case "register_failed":
                                return qsTr("Failed to register the global shortcut.")
                            default:
                                return qsTr("Global shortcuts require Accessibility / Input Monitoring permission in System Settings.")
                        }
                    }

                    Button {
                        visible: AppCentral.wake.needsPermissionShortcut
                        text: qsTr("Open System Settings")
                        onClicked: AppCentral.wake.openPermissionSettings()
                    }
                }
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text {
            typography: Typography.BodyStrong
            text: qsTr("Automations")
        }

        SettingExpander {
            Layout.fillWidth: true
            title: qsTr("Automatic hide behavior")
            icon.name: "ic_fluent_slide_hide_20_regular"
            description: qsTr("Choose what happens when an automatic hide rule is triggered")

            action: ComboBox {
                id: modeSelector
                Layout.preferredWidth: 180
                model: ListModel {
                    ListElement { text: qsTr("Hide Widgets"); value: "hide" }
                    ListElement { text: qsTr("Switch to mini mode"); value: "mini_mode" }
                    ListElement { text: qsTr("Floating widget"); value: "floating_widget" }
                    ListElement { text: qsTr("Completely Hide"); value: "fully_hide" }
                }
                textRole: "text"
                valueRole: "value"
                enabled: !Configs.isKeyLocked("interactions.hide.action")
                onCurrentValueChanged: if (focus) Configs.set("interactions.hide.action", currentValue) // !important "focus"!!!
                Component.onCompleted: currentIndex = indexOfValue(Configs.data.interactions.hide.action)
            }

            SettingItem {
                ColumnLayout {
                    Layout.fillWidth: true
                    CheckBox {
                        Layout.fillWidth: true
                        text: qsTr("Hide when in class")
                        enabled: !Configs.isKeyLocked("interactions.hide.in_class")
                        onCheckedChanged: Configs.set("interactions.hide.in_class", checked)
                        Component.onCompleted: checked = Configs.data.interactions.hide.in_class
                    }
                    CheckBox {
                        Layout.fillWidth: true
                        text: qsTr("Hide when a window is maximized")
                        enabled: !Configs.isKeyLocked("interactions.hide.maximized") && Qt.platform.os === "windows"
                        onCheckedChanged: Configs.set("interactions.hide.maximized", checked)
                        Component.onCompleted: checked = Configs.data.interactions.hide.maximized
                    }
                    CheckBox {
                        Layout.fillWidth: true
                        text: qsTr("Hide when a window enters fullscreen")
                        enabled: !Configs.isKeyLocked("interactions.hide.fullscreen") && Qt.platform.os === "windows"
                        onCheckedChanged: Configs.set("interactions.hide.fullscreen", checked)
                        Component.onCompleted: checked = Configs.data.interactions.hide.fullscreen
                    }

                }
            }
        }

        SettingCard {
            Layout.fillWidth: true
            icon.name: "ic_fluent_class_20_regular"
            title: qsTr("Never Auto-Hide These Courses")
            description: qsTr("Pick courses from your schedules. They will never be auto-hidden, whether triggered by class time, maximized windows or fullscreen.")

            Button {
                id: exemptButton
                text: root.exemptCount > 0
                    ? qsTr("Select Courses (%1)").arg(root.exemptCount)
                    : qsTr("Select Courses")
                enabled: !Configs.isKeyLocked("interactions.hide.no_hide_subjects")
                onClicked: exemptPopup.open()
            }
        }
    }

    NeverHideCoursesPopup {
        id: exemptPopup
    }
}
