import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import RinUI
import ClassWidgets.Theme

Widget {
    id: root
    // text: qsTr("time")
    property var dateTime: {
        "year": 1900,
        "month": 1,
        "day": 1,
        "weekday": 0,
        "hour": 0,
        "minute": 0,
        "second": 0
    }

    readonly property bool animated: settings.digit_animation !== false
    readonly property bool showSeconds: settings.show_seconds !== false
    readonly property bool showDate: settings.show_date !== false
    readonly property bool showYear: settings.show_year === true
    readonly property bool showMonth: settings.show_month !== false
    readonly property bool showDay: settings.show_day !== false
    readonly property bool showWeekday: settings.show_weekday !== false
    readonly property bool alternateLayout: settings.title_mode === "alternate"
    readonly property int alternateInterval: settings.alternate_interval || 3000

    property int titleMode: 0

    function dateString() {
        if (!showDate)
            return ""
        let parts = []
        if (showYear) parts.push("yyyy")
        if (showMonth) parts.push("MMMM")
        if (showDay) parts.push("d")
        if (parts.length === 0)
            return ""
        let jsDate = new Date(dateTime.year, dateTime.month - 1, dateTime.day)
        return Qt.locale().toString(jsDate, parts.join(" "))
    }

    function weekdayString() {
        return Qt.locale().dayName(dateTime.weekday, Locale.LongFormat)
    }

    text: {
        let datePart = dateString()
        let weekPart = showWeekday ? weekdayString() : ""
        if (datePart !== "" && weekPart !== "") {
            if (alternateLayout)
                return titleMode === 0 ? datePart : weekPart
            return datePart + "  " + weekPart
        }
        return datePart !== "" ? datePart : weekPart
    }

    Timer {
        id: titleTimer
        interval: Math.max(500, alternateInterval)
        running: root.alternateLayout && root.showDate && root.showWeekday
        repeat: true
        onTriggered: root.titleMode = (root.titleMode + 1) % 2
    }

    RowLayout {
        anchors.centerIn: parent
        spacing: 0

        Loader {
            id: hourDigits
            sourceComponent: root.animated ? animatedHour : staticHour
        }
        Title {
            Layout.bottomMargin: font.pixelSize * 0.1
            text: ":"
        }
        Loader {
            id: minuteDigits
            sourceComponent: root.animated ? animatedMinute : staticMinute
        }
        Title {
            Layout.bottomMargin: font.pixelSize * 0.1
            text: ":"
            visible: root.showSeconds
        }
        Loader {
            id: secondDigits
            sourceComponent: root.animated ? animatedSecond : staticSecond
            visible: root.showSeconds
        }
    }

    Component {
        id: animatedHour
        AnimatedDigits {
            value: dateTime.hour || "00"
        }
    }
    Component {
        id: animatedMinute
        AnimatedDigits {
            value: dateTime.minute || "00"
        }
    }
    Component {
        id: animatedSecond
        AnimatedDigits {
            value: dateTime.second || "00"
        }
    }
    Component {
        id: staticHour
        Title {
            text: dateTime.hour || "00"
        }
    }
    Component {
        id: staticMinute
        Title {
            text: dateTime.minute || "00"
        }
    }
    Component {
        id: staticSecond
        Title {
            text: dateTime.second || "00"
        }
    }

    Connections {
        target: AppCentral.scheduleRuntime
        function onUpdated() {
            if (backend) {
                root.dateTime = backend.getDateTime()
            }
        }
    }

    Component.onCompleted: {
        Qt.callLater(function() {
            if (backend) {
                dateTime = backend.getDateTime()
            }
        })
    }
}
