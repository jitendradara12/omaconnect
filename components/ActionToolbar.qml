pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Column {
    id: root

    required property var panel

    width: parent ? parent.width : 0
    spacing: Style.space(8)
    visible: !!(panel && panel.device && panel.device.paired && panel.device.reachable)

    readonly property var bar: panel ? panel.bar : null
    readonly property var service: panel ? panel.service : null
    readonly property var device: panel ? panel.device : null
    readonly property color foreground: bar ? bar.foreground : "#ffffff"
    readonly property string fontFamily: bar ? bar.fontFamily : "sans-serif"
    // One content line on each side, shared by every section. It is the theme's
    // control padding, so text in rows, cards and buttons lines up.
    readonly property int inset: Style.spacing.controlPaddingX

    PanelSeparator { foreground: root.foreground }

    PanelSectionHeader {
        // Shell-owned component fed by device.type: the stock shell renders
        // section headers as PlainText already; only a non-stock host is
        // outside this repo's control.
        text: (root.device && root.device.type && root.device.type !== "unknown") ? (root.device.type.toUpperCase() + " ACTIONS") : "ACTIONS"
        leftPadding: root.inset
        foreground: root.foreground
        fontFamily: root.fontFamily
    }

    Flow {
        id: actionFlow
        width: parent.width
        spacing: Style.space(6)

        // Share the leftover width, so one line of actions fills the panel
        // whatever the font. Actions that do not fit wrap at their own width.
        property int revision: 0
        readonly property int spare: {
            revision
            var used = spacing * Math.max(0, actionRepeater.count - 1)
            for (var i = 0; i < actionRepeater.count; i++) {
                var item = actionRepeater.itemAt(i)
                if (!item) return 0
                used += item.implicitWidth
            }
            return Math.max(0, Math.floor(width - used))
        }

        Repeater {
            id: actionRepeater
            model: panel ? panel.availableActions : []
            onItemAdded: actionFlow.revision++
            onItemRemoved: actionFlow.revision++
            delegate: CursorSurface {
                id: actionSurface
                required property string modelData
                required property int index
                readonly property string actionName: {
                    if (modelData === "ring") return "Ring"
                    if (modelData === "clipboard") return "Clipboard"
                    if (modelData === "file") return (root.service && root.service.fileBusy) ? "Cancel File" : "File"
                    if (modelData === "sms") return "SMS"
                    if (modelData === "ping") return "Ping"
                    if (modelData === "text") return "Text"
                    return modelData
                }
                readonly property string actionTooltip: {
                    if (modelData === "ring") return "Ring device to locate it"
                    if (modelData === "clipboard") return "Send clipboard to device"
                    if (modelData === "file") return (root.service && root.service.fileBusy) ? "Click to cancel active file transfer" : "Choose and send file to device"
                    if (modelData === "sms") return "Open SMS conversation app"
                    if (modelData === "ping") return "Send ping notification"
                    if (modelData === "text") return "Share text or link with device"
                    return modelData
                }
                readonly property string actionIcon: {
                    if (modelData === "ring") return "󰂚"
                    if (modelData === "clipboard") return "󰅌"
                    if (modelData === "file") return (root.service && root.service.fileBusy) ? "󰅖" : "󰈔"
                    if (modelData === "sms") return "󰍦"
                    if (modelData === "ping") return "󰵅"
                    if (modelData === "text") return "󰌹"
                    return ""
                }

                PanelToolTip {
                    visible: actionMouseArea.containsMouse
                    text: actionSurface.actionTooltip
                    fontFamily: root.fontFamily
                }

                implicitWidth: actionRowContent.implicitWidth + Style.space(16)
                // The first actions take the odd pixels of the division.
                width: implicitWidth + Math.floor(actionFlow.spare / actionRepeater.count)
                    + (index < actionFlow.spare % actionRepeater.count ? 1 : 0)
                implicitHeight: actionRowContent.implicitHeight + Style.space(8)
                radius: Style.cornerRadius
                hasCursor: panel.cursorActive && panel.focusSection === "actions" && panel.actionSelectedIndex === index
                current: (modelData === "ping" && panel.activeComposer === "ping") || (modelData === "text" && panel.activeComposer === "text") || (modelData === "file" && !!(root.service && root.service.fileBusy))
                foreground: root.foreground
                fill: Style.hoverFillFor(root.foreground, Commons.Color.accent)
                currentFill: Style.selectedFillFor(root.foreground, Commons.Color.accent)
                enabled: !root.service || (modelData === "file" ? true : (root.service.actionState !== "running"))

                MouseArea {
                    id: actionMouseArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: parent.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onEntered: {
                        panel.cursorActive = true
                        panel.focusSection = "actions"
                        panel.actionSelectedIndex = index
                    }
                    onClicked: panel.triggerAction(modelData)
                }

                Row {
                    id: actionRowContent
                    anchors.centerIn: parent
                    spacing: Style.space(6)

                    Text {
                        textFormat: Text.PlainText
                        visible: actionSurface.actionIcon !== ""
                        text: actionSurface.actionIcon
                        color: actionSurface.current ? Commons.Color.accent : root.foreground
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.caption
                        anchors.verticalCenter: parent.verticalCenter
                    }

                    Text {
                        id: actionBtnText
                        // Device-controlled string: PlainText so markup in a device-derived label is displayed, never parsed
                        textFormat: Text.PlainText
                        text: actionSurface.actionName
                        color: root.foreground
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        font.bold: actionSurface.current
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
            }
        }
    }
}
