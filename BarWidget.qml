pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "bridge" as OmaconnectBridge

BarWidget {
    id: root
    moduleName: "omaconnect"

    // Primary path: the bar host's scoped facade (service-capable under the
    // first-party bar). Fallback: the engine-wide bridge singleton -- under
    // replacement bars the facade's serviceFor() is a deliberate null stub,
    // so widgets they host would otherwise never see the service. The
    // binding re-evaluates on its own when the service publishes (or is
    // torn down). See bridge/Bridge.qml.
    readonly property var service: {
        var viaHost = bar && bar.shell && typeof bar.shell.serviceFor === "function"
            ? bar.shell.serviceFor("omaconnect") : null
        return viaHost || OmaconnectBridge.Bridge.service
    }
    readonly property var device: service ? service.selectedDevice : null
    readonly property string deviceName: device && typeof device.name === "string" ? device.name : "KDE Connect"
    // Judged on the selected device, like the percentage. Off until a first
    // scan has answered, so a shell restart does not flash the crossed-out icon.
    readonly property bool disconnected: !!(service && service.scanned
        && !(device && device.paired && device.reachable))
    readonly property bool hasBattery: !!(device && device.reachable && device.capabilities && device.capabilities.battery && device.battery >= 0)
    readonly property bool showBarBattery: !!(root.settings && root.settings.showBarBattery && root.hasBattery)
    // Independent of `showBarBattery`: the mark stays when the figure is hidden.
    readonly property bool charging: !!(root.hasBattery && (!root.settings || root.settings.showBatteryStats !== false)
        && (root.device.isCharging || root.device.charging))
    readonly property Item button: buttonItem
    readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false
    readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false

    implicitWidth: buttonItem.implicitWidth
    implicitHeight: barSize

    onBarChanged: injectPanel()
    onSettingsChanged: injectPanel()

    function injectPanel() {
        var target = panelLoader.item
        if (!target) return
        if ("hostWidget" in target) target.hostWidget = root
        if ("anchorItem" in target) target.anchorItem = buttonItem
        if ("bar" in target) target.bar = root.bar
        if ("settings" in target) target.settings = root.settings
    }

    function toggle() {
        if (panelLoader.item && panelLoader.item.toggle) panelLoader.item.toggle()
    }

    function togglePanel() {
        toggle()
    }

    function open() {
        if (panelLoader.item && panelLoader.item.open) panelLoader.item.open()
    }

    function close() {
        if (panelLoader.item && panelLoader.item.close) panelLoader.item.close()
    }

    function closeForPopoutSwitch() {
        if (panelLoader.item && panelLoader.item.closeForPopoutSwitch) panelLoader.item.closeForPopoutSwitch()
    }

    BarIconButton {
        id: buttonItem
        anchors.fill: parent
        bar: root.bar
        // Omarchy 4.5+ scales `text` down to fit a single icon, so the figure
        // goes in `labelText` there. 4.0 has no `labelText` and draws `text` at
        // its natural size. From 4.6 (`labelExtent`) the slot grows with the label.
        readonly property bool showLabel: root.showBarBattery && !buttonItem.vertical
        readonly property bool hasLabelText: "labelText" in buttonItem
        // The bolt sits on the icon's corner. Before 4.6 there is no
        // `labelExtent` to say where a figure leaves the icon, so beside one
        // the bolt is written with it instead.
        readonly property bool badgeFits: "labelExtent" in buttonItem
            || !(hasLabelText ? showLabel : root.showBarBattery)
        readonly property string inlineBolt: root.charging && !badgeFits ? "󱐋" : ""
        slotSize: {
            if (!showLabel) return Style.bar.iconSlot
            if (!("labelExtent" in buttonItem)) return Style.bar.iconSlot * 2
            // Narrow glyphs leave spare room around them: trim some of it.
            return Style.bar.iconSlot - Style.space(4)
        }
        text: {
            var type = root.device && root.settings && root.settings.showDeviceTypeIcons !== false ? root.device.type : ""
            var icon = "󰄜"
            if (root.service)
                icon = root.disconnected ? root.service.deviceOfflineIcon(type) : root.service.deviceTypeIcon(type)
            return root.showBarBattery && !hasLabelText ? (icon + " " + inlineBolt + root.device.battery + "%") : icon
        }
        // Assigned from code: naming `labelText` declaratively would stop the
        // widget from loading on a shell that does not have it.
        Component.onCompleted: {
            if (hasLabelText) {
                buttonItem.labelText = Qt.binding(function() {
                    return buttonItem.showLabel ? buttonItem.inlineBolt + root.device.battery + "%" : ""
                })
            }
        }
        // Device-controlled string in a shell-owned sink: root.deviceName comes
        // from the remote device. The stock shell already renders tooltips as
        // PlainText (see qs.Ui PanelToolTip), so this is display-safe there;
        // only a non-stock bar host is outside this repo's control.
        tooltipText: {
            var showBat = !root.settings || root.settings.showBatteryStats !== false
            if (showBat && root.hasBattery) {
                return root.deviceName + " (" + root.device.battery + "%)"
            }
            return root.deviceName
        }

        onPressed: function(b) {
            root.togglePanel()
        }

        Text {
            visible: root.charging && buttonItem.badgeFits
            textFormat: Text.PlainText
            text: "󱐋"
            color: Commons.Color.accent
            style: Text.Outline
            styleColor: Commons.Color.background
            font.family: buttonItem.fontFamily
            font.pixelSize: Math.round(Style.bar.iconSize * 0.8)
            anchors.centerIn: parent
            anchors.horizontalCenterOffset: Math.round(Style.bar.iconSize * 0.5)
                + ("labelExtent" in buttonItem ? buttonItem.labelExtent / 2 : 0)
            anchors.verticalCenterOffset: Math.round(Style.bar.iconSize * 0.3)
        }
    }

    IpcHandler {
        target: "omaconnect"

        function open(): void { root.open() }
        function close(): void { root.close() }
        function show(): void { root.open() }
        function hide(): void { root.close() }
        function toggle(): void { root.togglePanel() }
        function refresh(): void { if (root.service) root.service.refresh(true) }
    }

    Loader {
        id: panelLoader
        active: true
        source: Qt.resolvedUrl("Panel.qml")
        visible: false
        onLoaded: {
            root.injectPanel()
            Qt.callLater(root.injectPanel)
        }
    }
}
