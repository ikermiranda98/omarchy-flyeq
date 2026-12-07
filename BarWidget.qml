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

  property bool popupOpen: false

  readonly property var battery: backend.battery
  readonly property bool connected: backend.connected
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
    backend.listDevices()
  }

  function toggle() { togglePopup() }

  function togglePopup() {
    popupOpen = !popupOpen
    if (popupOpen)
      backend.listDevices()
  }

  visible: true
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property bool opened: popupOpen

  // `qs ipc call iker.flyeq open|close|toggle|connect` and the shell's
  // summon/hide routing both land here.
  ShellIpc {
    target: "iker.flyeq"

    function open() { root.open() }
    function close() { root.close() }
    function toggle() { root.toggle() }
    function connect() { backend.connectDevice("") }
    function disconnect() { backend.disconnectDevice() }
    function refresh() { backend.refresh() }
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Backend {
    id: backend
    demo: root.demo
    address: root.address
    channel: root.channel
  }

  // Auto-connect only when the tune-up asks for it, so starting the shell
  // does not page the earbuds behind the user's back.
  Connections {
    target: backend
    function onReadyChanged() {
      if (backend.ready && root.settings && root.settings.autoConnect === true
          && !backend.connected && !backend.demo)
        backend.connectDevice(root.address)
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: {
      if (root.bar && root.bar.vertical)
        return "󱡏"
      if (root.connected && root.level >= 0)
        return "󱡏 " + Commons.I18n.formatNumber(root.level) + " %"
      return "󱡏"
    }
    centerFigures: false
    tooltipText: {
      if (!root.connected)
        return strings.t("tooltip.off")
      var parts = [backend.deviceName || strings.t("title")]
      if (root.battery)
        parts.push("L " + root.battery.left + " % · R " + root.battery.right + " %")
      return parts.join(" · ")
    }
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton && root.connected)
        backend.setNoise(backend.noise === "anc" ? "off" : "anc")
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
      backend: backend
    }
  }
}
