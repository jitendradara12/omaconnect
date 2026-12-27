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
    spacing: Style.space(6)
    visible: !!(panel && panel.remoteCommandsVisible)

    readonly property var bar: panel ? panel.bar : null
    readonly property var service: panel ? panel.service : null
    readonly property var device: panel ? panel.device : null
    readonly property color foreground: bar ? bar.foreground : "#ffffff"
    readonly property string fontFamily: bar ? bar.fontFamily : "sans-serif"
    // One content line on each side, shared by every section. It is the theme's
    // control padding, so text in rows, cards and buttons lines up.
    readonly property int inset: Style.spacing.controlPaddingX
    // Puts the refresh glyph, not its button box, on the content line.
    readonly property int refreshTrail: Math.max(0, inset - Math.round((refreshCmdBtn.width - refreshCmdBtn.fontSize) / 2))
    readonly property bool hasMediaAbove: !!(panel && panel.mediaPlayerVisible)

    PanelSeparator {
        visible: !root.hasMediaAbove || (panel && panel.mediaExpanded)
        foreground: root.foreground
    }

    Row {
        width: parent.width
        spacing: Style.space(6)

        CursorSurface {
            width: Math.max(1, parent.width - (panel.commandsExpanded ? refreshCmdBtn.implicitWidth + Style.space(6) + root.refreshTrail : 0))
            implicitHeight: headerRow.implicitHeight + Style.space(6)
            hasCursor: panel.cursorActive && panel.focusSection === "commands" && !panel.commandsExpanded
            radius: Style.cornerRadius
            foreground: root.foreground
            fill: Style.hoverFillFor(root.foreground, Commons.Color.accent)
            currentFill: Style.selectedFillFor(root.foreground, Commons.Color.accent)

            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                onEntered: {
                    panel.cursorActive = true
                    panel.focusSection = "commands"
                }
                onClicked: panel.toggleCommandsExpanded()
            }

            Row {
                id: headerRow
                anchors.left: parent.left
                anchors.leftMargin: root.inset
                anchors.verticalCenter: parent.verticalCenter
                spacing: Style.space(6)

                Text {
                    textFormat: Text.PlainText
                    text: panel.commandsExpanded ? "󰅀" : "󰅂"
                    color: root.foreground
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.caption
                    anchors.verticalCenter: parent.verticalCenter
                }

                PanelSectionHeader {
                    text: "REMOTE COMMANDS"
                    foreground: root.foreground
                    fontFamily: root.fontFamily
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }

        PanelActionButton {
            id: refreshCmdBtn
            visible: panel.commandsExpanded
            iconText: "󰑐"
            tooltipText: "Refresh commands"
            foreground: root.foreground
            fontFamily: root.fontFamily
            enabled: !!(root.service && !root.service.commandsLoading)
            onClicked: if (root.service && root.device) root.service.fetchRemoteCommands(root.device.id)
        }
    }

    Column {
        visible: panel.commandsExpanded
        width: parent.width
        spacing: Style.space(6)

        Text {
            textFormat: Text.PlainText
            visible: !!root.service && root.service.commandsLoading
            leftPadding: root.inset
            text: "Loading commands..."
            color: Qt.darker(root.foreground, 1.4)
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
        }

        Text {
            textFormat: Text.PlainText
            visible: !!root.service && !root.service.commandsLoading && (!root.service.remoteCommands || root.service.remoteCommands.length === 0)
            leftPadding: root.inset
            text: "No remote commands configured"
            color: Qt.darker(root.foreground, 1.4)
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
        }

        Repeater {
            model: root.service ? root.service.remoteCommands : []
            delegate: CursorSurface {
                id: cmdSurface
                required property var modelData
                required property int index

                width: parent.width
                implicitHeight: cmdRow.implicitHeight + Style.space(8)
                hasCursor: panel.cursorActive && panel.focusSection === "commands" && panel.commandsExpanded && panel.commandSelectedIndex === index
                foreground: root.foreground
                fill: Style.hoverFillFor(root.foreground, Commons.Color.accent)
                currentFill: Style.selectedFillFor(root.foreground, Commons.Color.accent)

                MouseArea {
                    anchors.fill: parent
                    hoverEnabled: true
                    onEntered: {
                        panel.cursorActive = true
                        panel.focusSection = "commands"
                        panel.commandSelectedIndex = cmdSurface.index
                    }
                    onClicked: if (root.service && root.device && cmdSurface.modelData) root.service.executeRemoteCommand(root.device.id, cmdSurface.modelData.key)
                }

                Row {
                    id: cmdRow
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.leftMargin: root.inset
                    anchors.rightMargin: root.inset
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Style.space(6)

                    Text {
                        id: cmdIcon
                        textFormat: Text.PlainText
                        text: "󰘳"
                        color: Qt.darker(root.foreground, 1.4)
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.caption
                        anchors.verticalCenter: parent.verticalCenter
                    }

                    Text {
                        id: cmdBtnText
                        // Device-controlled string: PlainText so markup in a remote command name is displayed, never parsed
                        textFormat: Text.PlainText
                        text: cmdSurface.modelData ? cmdSurface.modelData.name : ""
                        color: root.foreground
                        font.family: root.fontFamily
                        font.pixelSize: Style.font.bodySmall
                        elide: Text.ElideRight
                        width: Math.max(1, parent.width - cmdIcon.implicitWidth - parent.spacing)
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
            }
        }
    }
}
