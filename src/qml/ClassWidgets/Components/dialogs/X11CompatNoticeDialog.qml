import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import RinUI
import QtQuick.Window as QQW

QQW.Window {
    id: x11CompatNoticeWindow
    visible: true
    width: screen.width
    height: screen.height
    color: "transparent"

    flags: Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.WA_TranslucentBackground

    onClosing: function(event) {
        event.accepted = false
        WindowManager.closeX11CompatNotice()
    }

    Dialog {
        id: x11CompatNoticeDialog
        width: Math.min(520, Math.max(340, Screen.width * 0.3))
        title: qsTr("X Compatible Mode enabled")
        modal: true
        closePolicy: Popup.NoAutoClose

        RowLayout {
            spacing: 12
            Layout.fillWidth: true

            Icon {
                Layout.alignment: Qt.AlignTop
                size: 42
                source: PathManager.images("icons/cw2_info.png")
            }

            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: qsTr(
                    "X Compatible Mode was enabled automatically because Class Widgets is running on GNOME Wayland.\n\n"
                    + "Windows now run through XWayland so they can stay on top, and input method support "
                    + "has been configured automatically.\n\n"
                    + "You can disable it in Settings > General."
                )
            }
        }

        standardButtons: Dialog.Ok
        onAccepted: WindowManager.closeX11CompatNotice()
    }

    Component.onCompleted: x11CompatNoticeDialog.open()
}
