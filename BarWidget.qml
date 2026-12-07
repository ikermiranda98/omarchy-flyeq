import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

// Menu-bar entry for FlyEQ: an earbud glyph with the lower battery, opening
// the whole controller card on click, the way the macOS menu-bar app does.
BarWidget {
  id: root
  moduleName: "iker.flyeq"

  // Persisted through this widget's inline shell.json entry, e.g.
  //   { "id": "iker.flyeq", "demo": false, "address": "AA:BB:CC:DD:EE:FF" }
  property bool demo: settings && settings.demo === true
  property string address: settings && settings.address ? String(settings.address) : ""
  property int channel: settings && settings.channel ? Number(settings.channel) : 0
  property bool notifyLowBattery: setting("notifyLowBattery", true)
  property bool osd: setting("osd", true)
  property string barLabel: String(setting("barLabel", "percent"))

  // The launcher's "FlyEQ (demo)" entry uses this without touching shell.json.
  property bool demoPreview: false

  property bool popupOpen: false

  readonly property var battery: daemon.battery
  readonly property bool connected: daemon.connected
  readonly property int level: {
    if (!battery)
      return -1
    var left = Number(battery.left)
    var right = Number(battery.right)
    if (!isFinite(left)) left = 100
    if (!isFinite(right)) right = 100
    return Math.min(left, right)
  }

  function close() { popupOpen = false }

  function open() {
    if (popupOpen)
      return
    popupOpen = true
    daemon.listDevices()
  }

  function toggle() { togglePopup() }

  function togglePopup() {
    popupOpen = !popupOpen
    if (popupOpen)
      daemon.listDevices()
  }

  function startDemo() {
    demoPreview = true
    popupOpen = true
    Qt.callLater(function() { daemon.listDevices() })
  }

  function exitDemo() {
    demoPreview = false
  }

  function cycleNoise() {
    var order = ["anc", "transparency", "off", "adaptive"]
    var index = order.indexOf(daemon.noise)
    daemon.setNoise(order[(index + 1) % order.length])
  }

  function barText() {
    if (!connected)
      return "󱡏"
    var mode = barLabel
    if (mode === "icon")
      return "󱡏"
    if (mode === "lr" && battery)
      return "󱡏 " + Commons.I18n.formatNumber(battery.left) + "/"
             + Commons.I18n.formatNumber(battery.right)
    if (mode === "low")
      return level >= 0 && level <= 20
        ? "󱡏 " + Commons.I18n.formatNumber(level) + " %" : "󱡏"
    if (level >= 0)
      return "󱡏 " + Commons.I18n.formatNumber(level) + " %"
    return "󱡏"
  }

  visible: true
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property bool opened: popupOpen

  // `qs ipc call iker.flyeq open|close|toggle|connect` and the shell's
  // summon/hide routing both land here.
  Commons.ShellIpc {
    target: "iker.flyeq"

    function open() { root.open() }
    function close() { root.close() }
    function toggle() { root.toggle() }
    function connect() { daemon.connectDevice("") }
    function disconnect() { daemon.disconnectDevice() }
    function refresh() { daemon.refresh() }
    function demo() { root.startDemo() }
    function exitDemo() { root.exitDemo() }
    function reconnect() { daemon.reconnect() }
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Backend {
    id: daemon
    demo: root.demo || root.demoPreview
    address: root.address
    channel: root.channel
    notifyLowBattery: root.notifyLowBattery
    osd: root.osd
  }

  // Auto-connect only when the tune-up asks for it, so starting the shell
  // does not page the earbuds behind the user's back.
  Connections {
    target: daemon
    function onReadyChanged() {
      if (daemon.ready && root.settings && root.settings.autoConnect === true
          && !daemon.connected && !daemon.demo)
        daemon.connectDevice(root.address)
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.bar && root.bar.vertical ? "󱡏" : root.barText()
    centerFigures: false
    tooltipText: {
      if (!root.connected)
        return strings.t("tooltip.off")
      var parts = [daemon.deviceName || strings.t("title")]
      if (root.battery)
        parts.push("L " + root.battery.left + " % · R " + root.battery.right + " %")
      if (daemon.codec)
        parts.push(daemon.codec)
      if (daemon.rssi)
        parts.push(daemon.rssi + " dBm")
      return parts.join(" · ")
    }
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton && root.connected)
        daemon.setNoise(daemon.noise === "anc" ? "off" : "anc")
      else if (mouseButton === Qt.MiddleButton && root.connected)
        root.cycleNoise()
      else
        root.togglePopup()
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(360))
    contentHeight: popup.fittedContentHeight(controls.implicitHeight)

    Controls {
      id: controls
      width: parent.width
      backend: daemon
      onRequestDemo: root.startDemo()
      onRequestExitDemo: root.exitDemo()
    }
  }
}
