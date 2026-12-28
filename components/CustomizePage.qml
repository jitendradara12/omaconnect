pragma ComponentBehavior: Bound
import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Column {
    id: root

    required property var panel

    width: parent ? parent.width : 0
    spacing: Style.space(2)

    readonly property var bar: panel ? panel.bar : null
    readonly property color foreground: bar ? bar.foreground : "#ffffff"
    readonly property string fontFamily: bar ? bar.fontFamily : "sans-serif"
    // One content line on each side, shared by every section. It is the theme's
    // control padding, so text in rows, cards and buttons lines up.
    readonly property int inset: Style.spacing.controlPaddingX

    // Every on/off preference in manifest.json, with its default, in page order.
    readonly property var allOptions: [
        { group: "BAR", key: "showBarBattery", label: "Battery percentage", fallback: false },
        { group: "BAR", key: "showDeviceTypeIcons", label: "Device type icons", fallback: true },
        { group: "DEVICE STATUS", key: "showBatteryStats", label: "Battery and charging", fallback: true },
        { group: "DEVICE STATUS", key: "showNetworkStats", label: "Network signal", fallback: true },
        { group: "SECTIONS", key: "showMediaPlayer", label: "Media player", fallback: true },
        { group: "SECTIONS", key: "showRemoteCommands", label: "Remote commands", fallback: true },
        { group: "SECTIONS", key: "showTailscale", label: "Network discovery", fallback: true },
        { group: "SECTIONS", key: "showTroubleshooting", label: "Troubleshooting help", fallback: true },
        { group: "PHONE ACTIONS", key: "showActionRing", label: "Ring", fallback: true },
        { group: "PHONE ACTIONS", key: "showActionClipboard", label: "Clipboard", fallback: true },
        { group: "PHONE ACTIONS", key: "showActionFile", label: "File", fallback: true },
        { group: "PHONE ACTIONS", key: "showActionSms", label: "SMS", fallback: true },
        { group: "PHONE ACTIONS", key: "showActionPing", label: "Ping", fallback: false },
        { group: "PHONE ACTIONS", key: "showActionText", label: "Text", fallback: true }
    ]
    // A vertical bar has no room for the figure, so there is nothing to switch.
    readonly property var options: bar && bar.vertical
        ? allOptions.filter(function(option) { return option.key !== "showBarBattery" })
        : allOptions

    function rowAt(index) {
        return rows.itemAt(index)
    }

    Row {
        x: Math.max(0, root.inset - Math.round((backButton.width - backButton.fontSize) / 2))
        spacing: Style.space(6)

        PanelActionButton {
            id: backButton
            iconText: "󰁍"
            tooltipText: "Back"
            foreground: root.foreground
            fontFamily: root.fontFamily
            onClicked: root.panel.closeCustomize()
        }

        Text {
            textFormat: Text.PlainText
            text: "Customize"
            color: root.foreground
            font.family: root.fontFamily
            font.pixelSize: Style.font.title
            font.bold: true
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    Repeater {
        id: rows
        model: root.options

        delegate: Column {
            id: entry

            required property var modelData
            required property int index
            readonly property bool startsGroup: index === 0 || root.options[index - 1].group !== modelData.group

            width: root.width
            spacing: Style.space(6)
            topPadding: startsGroup ? Style.space(6) : 0

            PanelSeparator {
                visible: entry.startsGroup
                foreground: root.foreground
            }

            PanelSectionHeader {
                visible: entry.startsGroup
                text: entry.modelData.group
                leftPadding: root.inset
                foreground: root.foreground
                fontFamily: root.fontFamily
            }

            CursorSurface {
                width: parent.width
                implicitHeight: optionSwitch.implicitHeight + Style.space(6)
                hasCursor: !!(root.panel.cursorActive && root.panel.customizeIndex === entry.index)
                radius: Style.cornerRadius
                foreground: root.foreground
                fill: Style.hoverFillFor(root.foreground, Commons.Color.accent)
                currentFill: Style.selectedFillFor(root.foreground, Commons.Color.accent)

                MouseArea {
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onEntered: {
                        root.panel.cursorActive = true
                        root.panel.customizeIndex = entry.index
                    }
                    onClicked: root.panel.toggleOption(entry.modelData)
                }

                Text {
                    textFormat: Text.PlainText
                    anchors.left: parent.left
                    anchors.leftMargin: root.inset
                    anchors.right: optionSwitch.left
                    anchors.rightMargin: Style.space(8)
                    anchors.verticalCenter: parent.verticalCenter
                    text: entry.modelData.label
                    color: root.foreground
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.bodySmall
                    elide: Text.ElideRight
                }

                ToggleSwitch {
                    id: optionSwitch
                    anchors.right: parent.right
                    anchors.rightMargin: root.inset
                    anchors.verticalCenter: parent.verticalCenter
                    checked: !!root.panel.getSetting(entry.modelData.key, entry.modelData.fallback)
                    // The row owns the click and the cursor.
                    interactive: false
                    foreground: root.foreground
                }
            }
        }
    }
}
