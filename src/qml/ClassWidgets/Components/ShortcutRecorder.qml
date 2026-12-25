import QtQuick
import QtQuick.Controls
import RinUI


Item {
    id: root

    property string value: ""
    property bool recording: false
    signal shortcutRecorded(string shortcut)

    implicitWidth: 220
    implicitHeight: 34
    focus: recording

    onRecordingChanged: {
        if (recording)
            forceActiveFocus()
    }

    onActiveFocusChanged: {
        if (!activeFocus && recording)
            recording = false
    }

    onEnabledChanged: {
        if (!enabled)
            recording = false
    }

    Button {
        anchors.fill: parent
        visible: !root.recording
        enabled: root.enabled
        text: root.value.length > 0 ? root.value : qsTr("Not set")
        onClicked: root.recording = true
    }

    Rectangle {
        anchors.fill: parent
        visible: root.recording
        radius: 6
        color: "transparent"
        border.width: 1
        border.color: Theme.currentTheme.colors.cardBorderColor

        Text {
            anchors.centerIn: parent
            text: qsTr("Press shortcut… (Esc to cancel)")
        }

        MouseArea {
            anchors.fill: parent
            onClicked: root.forceActiveFocus()
        }
    }

    Keys.onPressed: (event) => {
        if (!root.recording)
            return
        event.accepted = true
        if (event.isAutoRepeat)
            return
        // Esc 取消录制
        if (event.key === Qt.Key_Escape) {
            root.recording = false
            return
        }
        const combo = AppCentral.wake.formatHotkey(event.key, event.modifiers)
        if (combo.length > 0) {
            root.value = combo
            root.shortcutRecorded(combo)
            root.recording = false
        }
    }

    Keys.onReleased: (event) => {
        if (root.recording)
            event.accepted = true
    }
}
