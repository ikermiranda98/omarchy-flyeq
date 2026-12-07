import QtQuick
import QtQuick.Controls as QQC
import qs.Commons
import qs.Ui
import qs.Commons as Commons
import "ui"

// The whole popup card. Kept separate from BarWidget.qml so the same content
// can be rendered on its own for a screenshot (see preview/).
Item {
  id: root

  property var backend: null
  property bool busy: false
  property int page: 0

  readonly property var freqs: [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
  readonly property var freqLabels: ["32", "64", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]

  property var gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
  property bool dragging: false
  property int selectedBand: 5

  property var undoStack: []
  property bool undoAvailable: false
  property var abSnapshot: null
  property bool abActive: false
  property bool localEdit: false
  // Slider writes are gated: one EQ frame in flight at a time and only the
  // newest curve is kept while it is out. Otherwise a slow first fit makes
  // the earbuds replay every intermediate curve once the drag stops.
  property bool eqPending: false
  property bool eqInFlight: false
  property int eqSeq: 0
  property string lastEqSent: ""

  property var tr: strings

  readonly property color fg: Commons.Color.popups.text
  readonly property color accent: Commons.Color.accent
  readonly property color urgent: Commons.Color.urgent
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.58)
  readonly property color faint: Qt.rgba(fg.r, fg.g, fg.b, 0.28)

  readonly property bool connected: backend ? backend.connected : false
  readonly property bool connecting: backend ? backend.connecting : false
  readonly property bool demo: backend ? backend.demoActive : false
  readonly property var battery: backend ? backend.battery : null
  readonly property string noise: backend ? backend.noise : ""
  readonly property int preset: backend ? backend.preset : -1
  readonly property int group: backend ? backend.group : -1
  readonly property bool eqRejected: backend ? backend.eqRejected : false
  readonly property string chip: backend ? backend.chip : ""
  readonly property string firmware: backend ? backend.firmware : ""
  readonly property string modelName: backend ? backend.modelName : ""
  readonly property string address: backend ? backend.activeAddress : ""
  readonly property var options: backend && backend.options ? backend.options : ({})
  readonly property var customSlots: backend && backend.customSlots ? backend.customSlots : []
  readonly property string eqBase: backend ? backend.eqBase : ""
  readonly property string eqFitError: backend ? backend.eqFitError : ""
  readonly property bool audioPlaying: backend ? backend.audioPlaying : false
  readonly property string codec: backend ? backend.codec : ""
  readonly property int rssi: backend ? backend.rssi : 0
  readonly property var curveHz: backend ? backend.curveHz : []
  readonly property var curveDb: backend ? backend.curveDb : []
  readonly property var curveBaseDb: backend ? backend.curveBaseDb : []
  readonly property var profileNames: backend ? backend.profileNames : []
  readonly property string activeProfile: backend ? backend.activeProfile : ""
  readonly property bool profileAuto: backend ? backend.profileAuto : true
  readonly property string profileStatus: backend ? backend.profileStatus : ""
  readonly property string exportJson: backend ? backend.exportJson : ""
  readonly property string exportPath: backend ? backend.exportPath : ""
  readonly property string backupPath: backend ? backend.backupPath : ""
  readonly property bool backupBusy: backend ? backend.backupBusy : false
  readonly property string diagnosticsPath: backend ? backend.diagnosticsPath : ""
  readonly property string error: backend ? backend.error : ""

  readonly property bool customEqActive: {
    for (let i = 0; i < gains.length; i++)
      if (Math.abs(gains[i]) > 0.001)
        return true
    return false
  }

  implicitWidth: Style.space(380)
  implicitHeight: Math.min(contentColumn.implicitHeight, Style.space(560))

  signal requestClose()
  signal requestDemo()
  signal requestExitDemo()

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Binding {
    target: root
    property: "gains"
    value: {
      var fromBackend = root.backend ? root.backend.eq : null
      var out = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
      if (!fromBackend)
        return out
      for (let i = 0; i < fromBackend.length; i++) {
        const band = fromBackend[i]
        for (let j = 0; j < root.freqs.length; j++)
          if (Math.abs(root.freqs[j] - Number(band.hz)) < 1)
            out[j] = Number(band.gain) || 0
      }
      return out
    }
    when: !root.dragging && !root.localEdit
    restoreMode: Binding.RestoreNone
  }

  Connections {
    target: root.backend
    function onStateReceived() {
      // The helper echoes the sequence number once it has fitted and sent the
      // curve. Until then we keep the newest local value queued instead of
      // overflowing the control channel.
      if (root.eqInFlight && root.backend && root.backend.eqSeq >= root.eqSeq) {
        root.eqInFlight = false
        eqAckTimer.stop()
      }
      // Hand the sliders back to the backend only when the echo is for the
      // newest curve we sent. A state that still carries an older sequence is
      // a leftover frame; applying its eq would yank the knob away from where
      // the mouse was released.
      if (!root.dragging && !root.eqInFlight && !root.eqPending
          && root.backend && root.backend.eqSeq >= root.eqSeq) {
        root.localEdit = false
        syncTimer.stop()
      }
      if (!root.connected) {
        root.eqPending = false
        root.eqInFlight = false
        root.lastEqSent = ""
        root.localEdit = false
        sendTimer.stop()
        syncTimer.stop()
        eqAckTimer.stop()
      } else if (root.eqPending && !sendTimer.running) {
        sendTimer.start()
      }
    }
  }

  function option(key, fallback) {
    var v = options ? options[key] : undefined
    return (v === undefined || v === null) ? fallback : v
  }

  function baseName() {
    if (!eqBase)
      return ""
    var map = {
      "sl": tr.t("preset.sl"),
      "pure-voice": tr.t("preset.voice"),
      "electric": tr.t("preset.electric"),
      "hifi": tr.t("preset.hifi"),
      "ultra-bass": tr.t("preset.bass"),
      "custom-1": tr.t("slot.1"),
      "custom-2": tr.t("slot.2"),
      "custom-3": tr.t("slot.3"),
      "custom-4": tr.t("slot.4")
    }
    return map[eqBase] !== undefined ? map[eqBase] : eqBase
  }

  function pushEq(final) {
    if (!backend || !connected)
      return
    // Until the helper echoes this curve, the slider's local value is the
    // truth.  Keeping the flag set on every interaction stops a late echo of
    // an older frame from pulling the knob back after the mouse is released.
    localEdit = true
    if (gains.join(",") === lastEqSent) {
      eqPending = false
      // That exact curve is already on the wire (or applied). There is no
      // echo left to wait for, so let the backend own the value again.
      if (!eqInFlight)
        localEdit = false
      return
    }
    if (eqInFlight && !final) {
      // Keep just this newest curve; the tick below sends it as soon as the
      // helper acknowledges the frame already on the wire.
      eqPending = true
      if (!sendTimer.running)
        sendTimer.start()
      return
    }
    // A release preempts the frame in flight: the helper abandons that fit
    // and applies this one, so the last value is heard ~0.3 s after letting
    // go instead of behind the previous intermediate curve.
    var bands = []
    for (let i = 0; i < freqs.length; i++)
      bands.push({ "hz": freqs[i], "gain": gains[i], "q": 2 })
    lastEqSent = gains.join(",")
    eqPending = false
    eqInFlight = true
    eqSeq += 1
    syncTimer.restart()
    eqAckTimer.restart()
    backend.setEq(bands, 0, eqSeq, !!final)
  }

  function schedulePush() {
    if (!backend || !connected)
      return
    localEdit = true
    eqPending = true
    // The first move goes out immediately (that is what makes the slider feel
    // attached to the sound); the timer then keeps only the latest value.
    if (!sendTimer.running) {
      pushEq()
      sendTimer.start()
    }
  }

  function beginEdit(index) {
    localEdit = true
    if (index >= 0)
      selectedBand = index
    undoStack = undoStack.concat([gains.slice()])
    if (undoStack.length > 20)
      undoStack = undoStack.slice(undoStack.length - 20)
    undoAvailable = true
    abActive = false
    abSnapshot = null
  }

  function setGain(index, value) {
    localEdit = true
    var next = gains.slice()
    next[index] = Math.round(Math.max(-12, Math.min(12, Number(value) || 0)) * 10) / 10
    gains = next
    selectedBand = index
  }

  function resetBand(index) {
    beginEdit(index)
    setGain(index, 0)
    pushEq()
  }

  function undo() {
    if (undoStack.length === 0)
      return
    var stack = undoStack.slice()
    var last = stack.pop()
    undoStack = stack
    undoAvailable = stack.length > 0
    gains = last
    abActive = false
    abSnapshot = null
    pushEq()
  }

  function flatten() {
    beginEdit(-1)
    gains = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    abActive = false
    abSnapshot = null
    eqPending = false
    eqInFlight = false
    lastEqSent = ""
    if (backend && connected) {
      localEdit = true
      syncTimer.restart()
      backend.flat()
    }
  }

  function toggleAB() {
    if (abActive) {
      if (abSnapshot)
        gains = abSnapshot
      abActive = false
      abSnapshot = null
    } else {
      abSnapshot = gains.slice()
      gains = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
      abActive = true
    }
    pushEq()
  }

  function chooseGroup(value) {
    var index = parseInt(value)
    if (isNaN(index) || !backend)
      return
    // Keep the user's curve: the helper re-layers it over the new base.
    if (index < 5)
      backend.setPreset(index)
    else
      backend.selectGroup(index)
  }

  function saveProfile(name) {
    if (!backend)
      return
    var label = String(name || "").trim() || activeProfile || "My EQ"
    backend.saveProfile(label)
  }

  function loadProfile(name) { if (backend) backend.loadProfile(name) }
  function deleteProfile(name) { if (backend) backend.deleteProfile(name) }
  function setProfileAuto(enabled) { if (backend) backend.setProfileAuto(enabled) }
  function exportProfile() { if (backend) backend.exportProfile(activeProfile) }
  function copyProfile() { if (backend) backend.copyProfile() }
  function pasteProfile() { if (backend) backend.pasteProfile() }
  function importProfileText(text) { if (backend) backend.importProfileText(text) }
  function enterDemo() { requestDemo() }
  function exitDemo() { requestExitDemo() }

  Timer {
    id: sendTimer
    // Sends the newest pending curve at most ~16 times a second, and only
    // when the previous frame has been acknowledged. Coalescing happens here,
    // so no backlog of intermediate curves can build up.
    interval: 60
    repeat: true
    onTriggered: {
      if (!root.eqPending) {
        stop()
        return
      }
      root.pushEq()
    }
  }

  Timer {
    id: eqAckTimer
    // If the helper never echoes (process died, link lost), unfreeze the
    // slider instead of leaving every later move queued forever. Kept well
    // above a slow frame so a healthy helper never gets a second frame queued.
    interval: 2500
    onTriggered: {
      if (!root.eqInFlight)
        return
      root.eqInFlight = false
      if (root.eqPending && !sendTimer.running)
        sendTimer.start()
    }
  }

  Timer {
    id: syncTimer
    interval: 1200
    onTriggered: {
      // Never hand the value back to the backend while the user is still
      // holding the knob or a curve is queued; a slow frame would otherwise
      // snap the slider to the previous value.
      if (root.dragging || root.eqInFlight || root.eqPending) {
        restart()
        return
      }
      root.localEdit = false
    }
  }

  Flickable {
    id: flick
    width: parent.width
    height: Math.min(contentColumn.implicitHeight, Style.space(560))
    contentWidth: width
    contentHeight: contentColumn.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    interactive: contentHeight > height

    HoverHandler { id: flickHover }

    QQC.ScrollBar.vertical: QQC.ScrollBar {
      policy: QQC.ScrollBar.AsNeeded
      active: flick.moving || flickHover.hovered
      width: Style.space(4)
    }

    Column {
      id: contentColumn
      width: flick.width
      spacing: Style.space(10)

      Header { width: parent.width; controls: root }

      ButtonGroup {
        width: parent.width
        visible: root.connected
        options: [
          { value: "sound", label: root.tr.t("tab.sound") },
          { value: "device", label: root.tr.t("tab.device") }
        ]
        value: root.page === 0 ? "sound" : "device"
        foreground: root.fg
        accent: root.accent
        fontSize: Style.font.bodySmall
        onChanged: function(value) { root.page = value === "device" ? 1 : 0 }
      }

      BatteryCard {
        width: parent.width
        visible: root.page === 0 && root.battery !== null
        controls: root
      }

      NoiseSection {
        width: parent.width
        visible: root.page === 0 && root.connected
        controls: root
      }

      SoundSection {
        width: parent.width
        visible: root.page === 0 && root.connected
        controls: root
      }

      EqualizerSection {
        width: parent.width
        visible: root.page === 0 && root.connected
        controls: root
      }

      ProfilesSection {
        width: parent.width
        visible: root.page === 0 && root.connected
        controls: root
      }

      DeviceSection {
        width: parent.width
        visible: root.page === 1 && root.connected
        controls: root
      }

      ConnectionSection {
        width: parent.width
        visible: !root.connected
        controls: root
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        visible: root.connected && root.error !== ""
        text: root.error
        color: root.urgent
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      Row {
        width: parent.width
        spacing: Style.space(8)
        visible: root.connected

        Text {
          width: parent.width - disconnectButton.implicitWidth - Style.space(8)
          textFormat: Text.PlainText
          text: root.demo ? root.tr.t("demoHint") : root.tr.t("footerHint")
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          wrapMode: Text.WordWrap
          anchors.verticalCenter: parent.verticalCenter
        }

        Button {
          id: disconnectButton
          text: root.demo ? root.tr.t("demo.exit") : root.tr.t("disconnect")
          foreground: root.fg
          accent: root.accent
          fontSize: Style.font.caption
          horizontalPadding: Style.space(8)
          verticalPadding: Style.space(4)
          onClicked: {
            if (root.demo)
              root.exitDemo()
            else if (root.backend)
              root.backend.disconnectDevice()
          }
        }
      }
    }
  }
}
