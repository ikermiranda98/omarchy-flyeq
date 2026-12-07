import QtQuick
import Quickshell.Io

// Front end for helper/flyeqd.py: one long-lived Python process that speaks
// RACE over RFCOMM to the earbuds, and newline-delimited JSON with us.
Item {
  id: root

  // Requested by the user. Backend restarts the helper when either changes.
  property bool demo: false
  property string address: ""
  property int channel: 0
  property bool notifyLowBattery: true
  property bool osd: true

  // Mirror of the daemon's state. `demoActive` and `activeAddress` are what
  // the helper reports, so assigning `demo`/`address` never loops.
  property bool ready: false
  property bool connected: false
  property bool connecting: false
  property bool demoActive: false
  property string deviceName: ""
  property string activeAddress: ""
  property string transport: ""
  property string chip: ""
  property string firmware: ""
  property string modelName: ""
  property var customSlots: []
  property var battery: null
  property string noise: ""
  property int preset: -1
  property int group: -1
  property var options: ({})
  property var eq: []
  property real master: 0
  property string eqBase: ""
  property string eqFitError: ""
  property bool eqRejected: false
  property int eqSeq: 0
  property bool audioPlaying: false
  property string codec: ""
  property int rssi: 0
  property var curveHz: []
  property var curveDb: []
  property var curveBaseDb: []
  property var profileNames: []
  property string activeProfile: ""
  property bool profileAuto: true
  property string profileStatus: ""
  property string exportJson: ""
  property string exportPath: ""
  property string backupPath: ""
  property bool backupBusy: false
  property string diagnosticsPath: ""
  property string error: ""
  property string errorKind: ""
  property var devices: []

  // True while the helper should stay up. Set false only by shutdown/restart.
  property bool wantRunning: true

  signal stateReceived()

  readonly property string helperPath: {
    var url = Qt.resolvedUrl("helper/flyeqd.py").toString()
    return decodeURIComponent(url.replace(/^file:\/\//, ""))
  }

  function send(object) {
    if (!helper.running)
      return
    helper.write(JSON.stringify(object) + "\n")
  }

  function connectDevice(address) {
    send({ "cmd": "connect", "address": address || "" })
  }

  function disconnectDevice() { send({ "cmd": "disconnect" }) }
  function refresh() { send({ "cmd": "status" }) }
  function listDevices() { send({ "cmd": "devices" }) }
  function setNoise(mode) { send({ "cmd": "noise", "mode": mode }) }
  function setPreset(index) { send({ "cmd": "preset", "index": index }) }
  function selectGroup(index) { send({ "cmd": "group", "index": index }) }
  function setOption(setting, value) { send({ "cmd": "option", "setting": setting, "value": value }) }
  function setEq(bands, masterGain, seq, final) { send({ "cmd": "eq", "bands": bands, "master": masterGain || 0, "seq": seq || 0, "final": !!final }) }
  function flat() { send({ "cmd": "flat" }) }
  function reidentify() { send({ "cmd": "identity" }) }
  function saveDiagnostics() { send({ "cmd": "diagnostics" }) }
  function reconnect() { send({ "cmd": "reconnect" }) }
  function backupDevice() { send({ "cmd": "backup" }) }
  function saveProfile(name) { send({ "cmd": "profile-save", "name": name || "" }) }
  function loadProfile(name) { send({ "cmd": "profile-load", "name": name || "" }) }
  function deleteProfile(name) { send({ "cmd": "profile-delete", "name": name || "" }) }
  function setProfileAuto(enabled) { send({ "cmd": "profile-auto", "enabled": !!enabled }) }
  function exportProfile(name) { send({ "cmd": "profile-export", "name": name || "" }) }
  function importProfileText(text) { send({ "cmd": "profile-import", "text": text || "" }) }
  function copyProfile() { send({ "cmd": "profile-copy" }) }
  function pasteProfile() { send({ "cmd": "profile-paste" }) }

  function restart() {
    root.wantRunning = false
    helper.running = false
    root.wantRunning = true
    Qt.callLater(function() {
      if (root.wantRunning)
        helper.running = true
    })
  }

  function handleLine(line) {
    var message
    try {
      message = JSON.parse(line)
    } catch (e) {
      return
    }
    if (message.event === "hello") {
      root.ready = true
      return
    }
    if (message.event === "devices") {
      root.devices = message.items || []
      return
    }
    if (message.event === "error") {
      root.error = message.message || ""
      return
    }
    if (message.event !== "state")
      return

    root.connected = !!message.connected
    root.connecting = !!message.connecting
    root.demoActive = !!message.demo
    root.deviceName = message.device || ""
    root.activeAddress = message.address || ""
    root.transport = message.transport || ""
    root.chip = message.chip || ""
    root.firmware = message.firmware || ""
    root.modelName = message.modelName || ""
    root.customSlots = message.customSlots || []
    root.battery = message.battery || null
    root.noise = message.noise || ""
    root.preset = (message.preset === null || message.preset === undefined) ? -1 : message.preset
    root.group = (message.group === null || message.group === undefined) ? -1 : message.group
    root.options = message.options || ({})
    root.eq = message.eq || []
    root.master = message.master || 0
    root.eqBase = message.eqBase || ""
    root.eqFitError = message.eqFitError || ""
    root.eqRejected = !!message.eqRejected
    if (message.eqSeq !== undefined)
      root.eqSeq = Number(message.eqSeq) || 0
    root.audioPlaying = !!message.audioPlaying
    root.codec = message.codec || ""
    root.rssi = Number(message.rssi) || 0
    root.curveHz = message.curveHz || []
    root.curveDb = message.curveDb || []
    root.curveBaseDb = message.curveBaseDb || []
    root.profileNames = message.profileNames || []
    root.activeProfile = message.activeProfile || ""
    root.profileAuto = message.profileAuto === undefined ? true : !!message.profileAuto
    root.profileStatus = message.profileStatus || ""
    root.exportJson = message.exportJson || ""
    root.exportPath = message.exportPath || ""
    root.backupPath = message.backupPath || ""
    root.backupBusy = !!message.backupBusy
    root.diagnosticsPath = message.diagnosticsPath || ""
    root.error = message.error || ""
    root.errorKind = message.errorKind || ""
    root.stateReceived()
  }

  onDemoChanged: restart()
  onAddressChanged: restart()
  onNotifyLowBatteryChanged: restart()
  onOsdChanged: restart()

  Component.onCompleted: helper.running = true

  Process {
    id: helper
    command: {
      var argv = ["python3", "-B", root.helperPath]
      if (root.demo)
        argv.push("--demo")
      if (root.address) {
        argv.push("--address")
        argv.push(root.address)
      }
      if (root.channel > 0) {
        argv.push("--channel")
        argv.push(String(root.channel))
      }
      if (!root.notifyLowBattery)
        argv.push("--no-notify")
      if (!root.osd)
        argv.push("--no-osd")
      return argv
    }
    stdinEnabled: true
    running: false
    stdout: SplitParser {
      onRead: function(line) { root.handleLine(line) }
    }
    stderr: SplitParser {
      onRead: function(line) { console.log(line) }
    }
    onExited: function(exitCode) {
      root.ready = false
      root.connected = false
      root.connecting = false
      if (root.wantRunning)
        restartTimer.restart()
    }
  }

  Timer {
    id: restartTimer
    interval: 2500
    onTriggered: if (root.wantRunning) helper.running = true
  }

  // Keep the batteries fresh while the control channel is open.
  Timer {
    interval: 45000
    repeat: true
    running: root.connected && !root.demoActive
    onTriggered: root.refresh()
  }
}
