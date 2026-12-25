import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import RinUI
import Qt5Compat.GraphicalEffects
import ClassWidgets.Components


FluentPage {
    id: root
    title: qsTr("Plugins")

    Component.onCompleted: {
        // 安全模式下没有外部插件在运行，跳过广场请求。
        if (!AppCentral.safeMode)
            PluginManager.checkPlazaUpdates()
    }

    // 安全模式：常驻且不可关闭的提示。
    // 插件列表照常显示，用户仍然可以启用/禁用/卸载，只是本次没有加载。
    SafeModeNotice {
        Layout.fillWidth: true
        text: qsTr(
            "Plugins are listed so you can still enable, disable or uninstall them, " +
            "but no third-party plugin is loaded in this session. " +
            "Changes take effect the next time you start normally."
        )
    }

    InfoBar {
        Layout.fillWidth: true
        title: qsTr("Note")
        text: qsTr(
            "Plugin Plaza is now available!"
        )
        severity: Severity.Info
        visible: !AppCentral.safeMode
    }

    function uninstallPlugin(pluginId) {
        if (PluginManager.uninstallPlugin(pluginId)) {
            floatLayer.createInfoBar({
                title: qsTr("Success"),
                text: qsTr(
                    "The plugin uninstall has been queued. " +
                    "Restart to apply it."
                ),
                severity: Severity.Success,
                timeout: 5000,
            })
        } else {
            floatLayer.createInfoBar({
                title: qsTr("Uninstall Failed"),
                text: qsTr("Failed to uninstall the plugin. Please try again later."),
                severity: Severity.Error,
                timeout: 5000,
            })
        }
    }

    function showPluginReplaceDialog(pluginData, callback) {
        pluginReplaceDialog.pluginName = pluginData.name || ""
        pluginReplaceDialog.pluginId = pluginData.id || ""
        pluginReplaceDialog.newVersion = pluginData.version || ""
        pluginReplaceDialog.existingVersion = pluginData.existing_version || ""
        pluginReplaceDialog.isUpdate = pluginData.version !== pluginData.existing_version

        pluginReplaceDialog.open()

        var acceptHandler = function() {
            if (callback) callback(true)
        }
        var rejectHandler = function() {
            if (callback) callback(false)
        }
        pluginReplaceDialog.accepted.connect(acceptHandler)
        pluginReplaceDialog.rejected.connect(rejectHandler)
    }

    function importPluginWithConflictCheck() {
        // 调用后端打开文件对话框并检查冲突
        var conflicts = PluginManager.importPlugin()

        if (conflicts.length > 0) {
            // 有冲突，显示确认对话框
            var conflict = conflicts[0]  // 暂时只处理第一个冲突
            showPluginReplaceDialog(conflict, function(confirmed) {
                if (confirmed) {
                    // 从冲突信息中获取zip路径
                    if (conflict.zip_path) {
                        performImport(conflict.zip_path)
                    }
                }
            })
        }
        // 如果没有冲突，后端已经在importPlugin中处理了导入
    }

    function proceedWithImport(zip_path) {
        if (!zip_path) {
            return
        }

        // 检查插件冲突
        var conflicts = PluginManager.checkPluginConflicts(zip_path)

        if (conflicts.length > 0) {
            // 有冲突，显示确认对话框
            var conflict = conflicts[0]  // 暂时只处理第一个冲突
            showPluginReplaceDialog(conflict, function(confirmed) {
                if (confirmed) {
                    performImport(zip_path)
                }
            })
        } else {
            // 没有冲突，直接导入
            performImport(zip_path)
        }
    }

    function performImport(zip_path) {
        if (PluginManager.importPluginWithPath(zip_path)) {
            floatLayer.createInfoBar({
                title: qsTr("Import queued"),
                text: qsTr("The plugin will be installed after restart."),
                severity: Severity.Success
            })
        }
    }

    function getPluginLoadFailure(plugin) {
        var failures = PluginManager.pluginLoadFailures
        if (!PluginManager.isPluginEnabled(plugin.id) && plugin._dev !== true)
            return null
        for (var index = failures.length - 1; index >= 0; --index) {
            if (failures[index].id === plugin.id)
                return failures[index]
        }
        return null
    }

    function hasPluginWarning(plugin) {
        return getPluginLoadFailure(plugin) !== null
            || !PluginManager.isPluginCompatible(plugin.id)
    }

    function pluginWarningColor(plugin) {
        return getPluginLoadFailure(plugin) !== null
            ? Colors.proxy.systemCriticalColor
            : Colors.proxy.systemCautionColor
    }

    function pluginWarningIcon(plugin) {
        return getPluginLoadFailure(plugin) !== null
            ? "ic_fluent_warning_20_filled"
            : "ic_fluent_info_20_filled"
    }

    function pluginWarningText(plugin) {
        var messages = []
        var failure = getPluginLoadFailure(plugin)
        if (failure !== null) {
            var stage = failure.stage ? failure.stage : qsTr("load")
            messages.push(
                qsTr("This plugin is enabled but failed to load during %1:\n%2")
                    .arg(stage)
                    .arg(failure.error)
            )
        }
        if (!PluginManager.isPluginCompatible(plugin.id)) {
            messages.push(
                qsTr(
                    "This plugin requires API version %1, but current API version is %2. \n" +
                    "It's incompatible and may cause unexpected issues."
                ).arg(plugin.api_version).arg(PluginManager.getAPIVersion())
            )
        }
        return messages.join("\n\n")
    }

    PluginReplaceConfirmDialog {
        id: pluginReplaceDialog
    }

    SettingExpander {
            Layout.fillWidth: true
            icon.source: PathManager.assets("images/icons/cw2_plugin.png")
            // icon.name: "ic_fluent_apps_20_regular"
            title: qsTr("Plugin Plaza")
            description: AppCentral.safeMode
                ? qsTr("Unavailable in safe mode: Plugin Plaza needs the plugins it manages to be loaded.")
                : qsTr("Manage plugin downloads and updates")

            action: RowLayout {
                spacing: 8

                InfoBadge {
                    visible: PluginManager.plazaUpdateCount > 0
                    text: PluginManager.plazaUpdateCount
                    severity: Severity.Warning
                }

                Button {
                    icon.name: "ic_fluent_arrow_download_20_regular"
                    text: qsTr("Updates and downloads")
                    // 安全模式下插件广场不可用
                    enabled: !AppCentral.safeMode
                    onClicked: PluginManager.openPlazaDownloads()
                }
            }

            SettingItem {
                title: qsTr("Automatically check for plugin updates")
                description: AppCentral.safeMode
                    ? qsTr("Unavailable in safe mode")
                    : ""

                Switch {
                    enabled: !AppCentral.safeMode
                    onCheckedChanged: Configs.set("plugins.auto_check_plaza_updates", checked)
                    Component.onCompleted: checked = Configs.data.plugins.auto_check_plaza_updates
                }
            }

            SettingItem {
                title: qsTr("Automatically install plugin updates")
                description: AppCentral.safeMode
                    ? qsTr("Unavailable in safe mode")
                    : ""

                Switch {
                    // 依赖"自动检查"：不检查就没有更新可装；安全模式下整体不可用。
                    enabled: !AppCentral.safeMode
                        && Configs.data.plugins.auto_check_plaza_updates
                    onCheckedChanged: Configs.set("plugins.auto_install_plaza_updates", checked)
                    Component.onCompleted: checked = Configs.data.plugins.auto_install_plaza_updates
                }
            }
        }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 4
        Text {
            typography: Typography.BodyStrong
            text: qsTr("Your plugins")
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                TextField {
                    Layout.maximumWidth: 300
                    Layout.fillWidth: true
                    id: searchField
                    placeholderText: qsTr("Search for plugins")
                }

                Item { Layout.fillWidth: true }

                Connections {
                    target: PluginManager

                    function onPluginImportSucceeded() {
                        floatLayer.createInfoBar({
                            title: qsTr("Success"),
                            text: qsTr("The plugin import has been queued. Restart to apply it."),
                            severity: Severity.Success,
                            timeout: 5000,
                        })
                    }

                    function onPluginImportFailed(msg) {
                        floatLayer.createInfoBar({
                            title: qsTr("Import Failed"),
                            text: qsTr("The selected plugin could not be imported.\n") + msg,
                            severity: Severity.Error,
                            timeout: 5000,
                        })
                    }
                }

                Button {
                    icon.name: "ic_fluent_add_20_regular"
                    text: qsTr("Import")
                    enabled: !Configs.isKeyLocked("plugins.enabled")
                    onClicked: {
                        importPluginWithConflictCheck()
                    }
                }
            }

            Segmented {
                id: segmented
                Layout.fillWidth: true

                SegmentedItem {
                    text: qsTr("All")
                }
                SegmentedItem {
                    text: qsTr("Enabled")
                }
                SegmentedItem {
                    text: qsTr("Disabled")
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6

                Repeater {
                    /// 搜索功能
                    model: PluginManager.plugins.filter(function(plugin) {
                        // 关键字搜索
                        var kw = searchField.text.trim().toLowerCase();
                        if (kw !== "") {
                            var tagsText = (plugin.tags ? plugin.tags.join(" ") : "").toLowerCase();
                            if (
                                plugin.name.toLowerCase().indexOf(kw) === -1 &&
                                plugin.author.toLowerCase().indexOf(kw) === -1 &&
                                // plugin.id.toLowerCase().indexOf(kw) === -1 &&
                                tagsText.indexOf(kw) === -1
                            ) {
                                return false;
                            }
                        }

                        // 启用/禁用过滤
                        var enabled = PluginManager.isPluginEnabled(plugin.id) || plugin._dev === true;
                        if (segmented.currentIndex === 1 && !enabled) return false; // 只显示启用
                        if (segmented.currentIndex === 2 && enabled) return false;  // 只显示禁用

                        return true
                    })

                    delegate: Card {
                        Layout.fillWidth: true
                        Layout.minimumHeight: 70
                        id: frame

                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 12

                            Rectangle {
                                color: Colors.proxy.backgroundColor
                                radius: 12
                                width: 48
                                height: 48
                                border.color: Colors.proxy.controlBorderColor
                                border.width: 1

                                Icon {
                                    id: pluginIcon
                                    name: !source ? "ic_fluent_apps_add_in_20_filled" : ""
                                    source: "icon" in modelData ? modelData.icon : ""
                                    anchors.fill: parent
                                    size: "icon" in modelData ? 48 : 32
                                    opacity: "icon" in modelData ? 1 : 0.5

                                    layer.enabled: true
                                    layer.effect: OpacityMask {
                                        anchors.fill: parent
                                        maskSource: Rectangle {
                                            width: pluginIcon.width
                                            height: pluginIcon.height
                                            radius: 12
                                        }
                                    }
                                }
                            }
                            ColumnLayout {
                                RowLayout {
                                    Layout.fillWidth: true
                                    InfoBadge {
                                        visible: modelData._type === "builtin"
                                        text: qsTr("Built-in")
                                        severity: Severity.Info
                                        solid: false
                                    }
                                    InfoBadge {
                                        visible: modelData._dev === true
                                        text: qsTr("Debug")
                                        severity: Severity.Warning
                                        solid: false
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.name
                                        wrapMode: Text.NoWrap
                                        elide: Text.ElideRight
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.author
                                    wrapMode: Text.NoWrap
                                    elide: Text.ElideRight
                                    typography: Typography.Caption
                                    color: Colors.proxy.textSecondaryColor
                                }
                            }

                            // 右侧区域
                            RowLayout {
                                Layout.alignment: Qt.AlignRight
                                spacing: 18
                                enabled: !Configs.isKeyLocked("plugins.enabled")

                                // 插件警告：加载失败和 API 兼容性问题
                                Icon {
                                    size: 24
                                    color: root.pluginWarningColor(modelData)
                                    name: root.pluginWarningIcon(modelData)
                                    visible: root.hasPluginWarning(modelData)
                                    opacity: pluginWarningHoverHandler.hovered ? 0.8 : 1

                                    TapHandler {
                                        onTapped: {
                                            pluginWarningFlyout.open()
                                        }
                                    }

                                    HoverHandler {
                                        id: pluginWarningHoverHandler
                                    }

                                    Flyout {
                                        id: pluginWarningFlyout
                                        width: 420
                                        text: root.pluginWarningText(modelData)
                                        buttonBox: Button {
                                            icon.name: "ic_fluent_copy_20_regular"
                                            text: qsTr("Copy")
                                            onClicked: {
                                                if (UtilsBackend.copyToClipboard(pluginWarningFlyout.text)) {
                                                    floatLayer.createInfoBar({
                                                        severity: Severity.Success,
                                                        text: qsTr("Copied"),
                                                    })
                                                }
                                            }
                                        }
                                    }

                                }

                                // 启用/禁用
                                Switch {
                                    text: !checked? qsTr("Disabled") : qsTr("Enabled")
                                    enabled: modelData._dev !== true && (modelData._type === "builtin" ? Configs.data.app.debug_mode : true)
                                    onToggled: PluginManager.setPluginEnabled(modelData.id, checked)

                                    Component.onCompleted: {
                                        checked = PluginManager.isPluginEnabled(modelData.id) || modelData._dev === true
                                    }
                                }

                                ToolButton {
                                    flat: true
                                    icon.name: "ic_fluent_more_horizontal_20_regular"
                                    onClicked: {
                                        actionMenu.open()
                                    }

                                    Menu {
                                        id: actionMenu

                                        MenuItem {
                                            icon.name: "ic_fluent_arrow_sync_20_regular"
                                            text: qsTr("Update")
                                            enabled: !PluginManager.plazaInstallActive
                                            visible: {
                                                var state = PluginManager.pluginUpdateStates[modelData.id]
                                                return state && state.update_available
                                            }
                                            onTriggered: PluginManager.installPlazaUpdate(modelData.id)
                                        }

                                        Menu {
                                            icon.name: "ic_fluent_open_20_regular"
                                            title: qsTr("Open In")
                                            MenuItem {
                                                icon.name: "ic_fluent_folder_open_20_regular"
                                                text: Qt.platform.os === "osx" ? qsTr("Finder") : qsTr("File Explorer")
                                                enabled: modelData._type !== "builtin"
                                                onTriggered: {
                                                    if (!PluginManager.openPluginFolder(modelData.id)) {
                                                        floatLayer.createInfoBar({
                                                            title: qsTr("Open Failed"),
                                                            text: qsTr("Failed to open the plugin folder."),
                                                            severity: Severity.Error,
                                                            timeout: 5000,
                                                        })
                                                    }
                                                }
                                            }
                                            MenuItem {
                                                icon.name: "ic_fluent_link_20_regular"
                                                text: qsTr("External Online Repository")
                                                enabled: "url" in modelData
                                                onTriggered: Qt.openUrlExternally(modelData.url)
                                            }
                                        }
                                        MenuSeparator { }
                                        MenuItem {
                                            icon.name: "ic_fluent_delete_20_regular"
                                            text: qsTr("Uninstall")
                                            enabled: modelData._type !== "builtin" && modelData._dev !== true
                                            onTriggered: {
                                                uninstallPlugin(modelData.id)     // 卸载插件
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
