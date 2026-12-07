import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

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
  readonly property bool customEqActive: {
    for (var i = 0; i < root.gains.length; i++)
      if (Math.abs(root.gains[i]) > 0.001)
        return true
    return false
  }

  implicitWidth: Style.space(360)
  implicitHeight: column.implicitHeight

  signal requestClose()

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Binding {
    target: root
    property: "gains"
    value: {
      var fromBackend = root.backend ? root.backend.eq : null
      var out = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
      if (!fromBackend)
        return out
      for (var i = 0; i < fromBackend.length; i++) {
        var band = fromBackend[i]
        for (var j = 0; j < root.freqs.length; j++)
          if (Math.abs(root.freqs[j] - Number(band.hz)) < 1)
            out[j] = Number(band.gain) || 0
      }
      return out
    }
    when: !root.dragging
    restoreMode: Binding.RestoreNone
  }

  function option(key, fallback) {
    var v = root.options ? root.options[key] : undefined
    return (v === undefined || v === null) ? fallback : v
  }

  function baseName() {
    if (!root.eqBase)
      return ""
    var map = {
      "sl": strings.t("preset.sl"),
      "pure-voice": strings.t("preset.voice"),
      "electric": strings.t("preset.electric"),
      "hifi": strings.t("preset.hifi"),
      "ultra-bass": strings.t("preset.bass"),
      "custom-1": strings.t("slot.1"),
      "custom-2": strings.t("slot.2"),
      "custom-3": strings.t("slot.3"),
      "custom-4": strings.t("slot.4")
    }
    return map[root.eqBase] !== undefined ? map[root.eqBase] : root.eqBase
  }

  function indexOfFrequency(hz) {
    for (var i = 0; i < root.freqs.length; i++)
      if (Math.abs(root.freqs[i] - Number(hz)) < 1)
        return i
    return -1
  }

  function pushEq() {
    if (!root.backend || !root.connected)
      return
    var bands = []
    for (var i = 0; i < root.freqs.length; i++)
      bands.push({ "hz": root.freqs[i], "gain": root.gains[i], "q": 2 })
    root.backend.setEq(bands, 0)
  }

  function schedulePush() {
    sendTimer.restart()
  }

  function flatten() {
    root.gains = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    if (root.backend && root.connected)
      root.backend.flat()
  }

  function choosePreset(value) {
    var index = parseInt(value)
    if (isNaN(index) || !root.backend)
      return
    // A factory preset rebuilds the buds' own EQ stage, so the helper also
    // flattens the live curve in its state (docs/protocol.md).
    root.backend.setPreset(index)
  }

  function chooseGroup(value) {
    var index = parseInt(value)
    if (isNaN(index) || !root.backend)
      return
    if (index < 5)
      root.backend.setPreset(index)
    else
      root.backend.selectGroup(index)
  }

  Timer {
    id: sendTimer
    interval: 120
    onTriggered: root.pushEq()
  }

  Column {
    id: column
    width: parent.width
    spacing: Style.space(10)

    // -- header --------------------------------------------------------------
    Row {
      width: parent.width
      spacing: Style.space(10)

      BorderSurface {
        id: badge
        width: Style.space(44)
        height: Style.space(44)
        radius: Style.cornerRadius
        color: Style.normalFillFor(root.fg, root.accent)
        borderSpec: Border.controlSpec("normal", root.fg, root.accent)

        Text {
          anchors.centerIn: parent
          textFormat: Text.PlainText
          text: "󱡏"
          color: root.fg
          font.family: Style.font.family
          font.pixelSize: Style.font.display
        }
      }

      Column {
        width: parent.width - badge.width - refreshButton.width - parent.spacing * 2
        spacing: Style.space(2)
        anchors.verticalCenter: parent.verticalCenter

        Text {
          textFormat: Text.PlainText
          text: strings.t("title")
          color: root.fg
          font.family: Style.font.family
          font.pixelSize: Style.font.title
          font.bold: true
        }

        Row {
          spacing: Style.space(5)
          width: parent.width

          Rectangle {
            width: Style.space(7)
            height: width
            radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            color: root.connected ? root.accent
              : root.connecting ? Commons.Color.warning
              : root.faint
          }

          Text {
            textFormat: Text.PlainText
            text: root.connecting ? strings.t("status.connecting")
              : root.demo ? strings.t("status.demo")
              : root.connected ? (root.backend.deviceName || strings.t("status.connected"))
              : strings.t("status.disconnected")
            color: root.dim
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
            elide: Text.ElideRight
            width: parent.width - Style.space(12)
            anchors.verticalCenter: parent.verticalCenter
          }
        }

        Text {
          textFormat: Text.PlainText
          visible: root.connected && (root.chip !== "" || root.firmware !== "")
          text: (root.chip !== "" ? root.chip : "?")
                + (root.firmware !== "" ? " · " + root.firmware : "")
          color: root.faint
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
          width: parent.width
        }
      }

      Button {
        id: refreshButton
        anchors.verticalCenter: parent.verticalCenter
        iconText: "󰑐"
        bordered: true
        foreground: root.fg
        accent: root.accent
        tooltipText: strings.t("refresh")
        enabled: root.connected
        opacity: enabled ? 1 : 0.4
        onClicked: root.backend.refresh()
      }
    }

    ButtonGroup {
      width: parent.width
      visible: root.connected
      options: [
        { value: "sound", label: strings.t("tab.sound") },
        { value: "device", label: strings.t("tab.device") }
      ]
      value: root.page === 0 ? "sound" : "device"
      foreground: root.fg
      accent: root.accent
      fontSize: Style.font.bodySmall
      onChanged: function(value) { root.page = value === "device" ? 1 : 0 }
    }

    // -- battery -------------------------------------------------------------
    Row {
      width: parent.width
      spacing: Style.space(6)
      visible: root.page === 0 && root.battery !== null

      Repeater {
        model: root.battery ? [
          { label: strings.t("battery.left"), value: root.battery.left, charging: root.battery.leftCharging },
          { label: strings.t("battery.right"), value: root.battery.right, charging: root.battery.rightCharging },
          { label: strings.t("battery.case"), value: root.battery.case, charging: root.battery.caseCharging }
        ] : []

        delegate: BorderSurface {
          required property var modelData
          width: (column.width - Style.space(12)) / 3
          height: Style.space(44)
          radius: Style.cornerRadius
          color: Style.normalFillFor(root.fg, root.accent)
          borderSpec: Border.controlSpec("normal", root.fg, root.accent)

          Column {
            anchors.centerIn: parent
            spacing: Style.space(2)

            Row {
              anchors.horizontalCenter: parent.horizontalCenter
              spacing: Style.space(3)

              Text {
                textFormat: Text.PlainText
                text: modelData.label
                color: root.dim
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
              }
              Text {
                textFormat: Text.PlainText
                text: modelData.charging ? "󰂄" : ""
                color: root.accent
                visible: text !== ""
                font.family: Style.font.family
                font.pixelSize: Style.font.caption
              }
            }

            Text {
              anchors.horizontalCenter: parent.horizontalCenter
              textFormat: Text.PlainText
              text: Commons.I18n.formatNumber(modelData.value) + " %"
              color: root.fg
              font.family: Style.font.family
              font.pixelSize: Style.font.subtitle
              font.bold: true
            }

            Rectangle {
              anchors.horizontalCenter: parent.horizontalCenter
              width: Style.space(46)
              height: Style.space(3)
              radius: height / 2
              color: root.faint

              Rectangle {
                width: parent.width * Math.max(0, Math.min(1, modelData.value / 100))
                height: parent.height
                radius: parent.radius
                color: modelData.value <= 15 ? root.urgent : root.accent
              }
            }
          }
        }
      }
    }

    // -- noise control -------------------------------------------------------
    Column {
      width: parent.width
      spacing: Style.space(5)
      visible: root.page === 0 && root.connected

      PanelSectionHeader { text: strings.t("noise.title"); foreground: root.fg }

      ButtonGroup {
        width: parent.width
        options: [
          { value: "off", label: strings.t("noise.off") },
          { value: "anc", label: strings.t("noise.anc") },
          { value: "transparency", label: strings.t("noise.transparency") },
          { value: "adaptive", label: strings.t("noise.adaptive") }
        ]
        value: root.noise
        foreground: root.fg
        accent: root.accent
        fontSize: Style.font.bodySmall
        onChanged: function(value) { root.backend.setNoise(value) }
      }

      Column {
        width: parent.width
        spacing: Style.space(3)
        visible: root.noise === "anc" || root.noise === "adaptive"

        Text {
          textFormat: Text.PlainText
          text: strings.t("noise.filter")
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        ButtonGroup {
          width: parent.width
          options: [
            { value: "1", label: strings.t("noise.filter.traffic") },
            { value: "2", label: strings.t("noise.filter.indoor") },
            { value: "3", label: strings.t("noise.filter.meditation") }
          ]
          value: String(root.option("ancFilter", 1))
          foreground: root.fg
          accent: root.accent
          fontSize: Style.font.caption
          onChanged: function(value) { root.backend.setOption(0x08, parseInt(value)) }
        }

        Text {
          width: parent.width
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          text: strings.t("noise.filter.hint")
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }
      }

      Column {
        width: parent.width
        spacing: Style.space(3)
        visible: root.noise !== "off"

        Toggle {
          width: parent.width
          label: strings.t("option.wind")
          description: strings.t("option.wind.desc")
          checked: root.option("wind", 1) === 1
          foreground: root.fg
          accent: root.accent
          onClicked: root.backend.setOption(0x10, checked ? 0 : 1)
        }

        Text {
          textFormat: Text.PlainText
          text: strings.t("option.windSensitivity")
          color: root.dim
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          visible: root.option("wind", 1) === 1
        }

        ButtonGroup {
          width: parent.width
          visible: root.option("wind", 1) === 1
          options: [
            { value: "0", label: strings.t("wind.low") },
            { value: "1", label: strings.t("wind.medium") },
            { value: "2", label: strings.t("wind.high") }
          ]
          value: String(root.option("windSensitivity", 1))
          foreground: root.fg
          accent: root.accent
          fontSize: Style.font.caption
          onChanged: function(value) { root.backend.setOption(0x16, parseInt(value)) }
        }
      }
    }

    // -- sound base ----------------------------------------------------------
    Column {
      width: parent.width
      spacing: Style.space(5)
      visible: root.page === 0 && root.connected

      PanelSectionHeader { text: strings.t("sound.title"); foreground: root.fg }

      ButtonGroup {
        width: parent.width
        options: [
          { value: "0", label: strings.t("preset.sl") },
          { value: "1", label: strings.t("preset.voice") },
          { value: "2", label: strings.t("preset.electric") },
          { value: "3", label: strings.t("preset.hifi") },
          { value: "4", label: strings.t("preset.bass") }
        ]
        value: root.preset >= 0 ? String(root.preset) : ""
        foreground: root.fg
        accent: root.accent
        fontSize: Style.font.bodySmall
        onChanged: function(value) { root.chooseGroup(value) }
      }

      ButtonGroup {
        width: parent.width
        visible: root.customSlots.length > 0
        options: root.customSlots.map(function(slot) {
          return {
            value: String(5 + slot),
            label: strings.t("slot." + (slot + 1))
          }
        })
        value: root.group >= 5 ? String(root.group) : ""
        foreground: root.fg
        accent: root.accent
        fontSize: Style.font.bodySmall
        onChanged: function(value) { root.chooseGroup(value) }
      }
    }

    // -- equalizer -----------------------------------------------------------
    Column {
      width: parent.width
      spacing: Style.space(6)
      visible: root.page === 0 && root.connected

      Row {
        width: parent.width

        PanelSectionHeader {
          id: eqHeader
          text: strings.t("eq.title")
          foreground: root.fg
          anchors.verticalCenter: parent.verticalCenter
        }

        Item {
          width: Math.max(0, parent.width - reset.implicitWidth - eqHeader.implicitWidth)
          height: 1
        }

        Button {
          id: reset
          text: strings.t("eq.flat")
          foreground: root.fg
          accent: root.accent
          fontSize: Style.font.caption
          horizontalPadding: Style.space(6)
          verticalPadding: Style.space(2)
          onClicked: root.flatten()
        }
      }

      Row {
        id: sliderRow
        width: parent.width
        spacing: Style.space(2)

        Repeater {
          model: root.freqs.length

          delegate: Item {
            id: band
            required property int index
            property real gain: root.gains[index] || 0
            property bool held: false

            readonly property real trackTop: Style.space(10)
            readonly property real trackHeight: Style.space(86)
            readonly property real trackWidth: Style.space(4)
            readonly property real centerY: trackTop + trackHeight / 2
            readonly property real knobY: trackTop + (1 - (gain + 12) / 24) * trackHeight

            width: (sliderRow.width - sliderRow.spacing * (root.freqs.length - 1)) / root.freqs.length
            height: trackTop + trackHeight + Style.space(16)

            function setFromY(y) {
              var value = 12 - ((y - trackTop) / trackHeight) * 24
              value = Math.round(Math.max(-12, Math.min(12, value)) * 10) / 10
              if (value === gain)
                return
              var next = root.gains.slice()
              next[band.index] = value
              root.gains = next
              root.schedulePush()
            }

            Text {
              anchors.horizontalCenter: parent.horizontalCenter
              y: 0
              textFormat: Text.PlainText
              text: (band.gain > 0 ? "+" : "") + Commons.I18n.formatNumber(band.gain, 0)
              color: root.accent
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
              visible: band.held
            }

            Rectangle {
              anchors.horizontalCenter: parent.horizontalCenter
              y: band.trackTop
              width: band.trackWidth
              height: band.trackHeight
              radius: width / 2
              color: root.faint
            }

            Rectangle {
              anchors.horizontalCenter: parent.horizontalCenter
              y: band.centerY
              width: band.trackWidth
              height: 1
              color: Qt.rgba(root.fg.r, root.fg.g, root.fg.b, 0.45)
            }

            Rectangle {
              anchors.horizontalCenter: parent.horizontalCenter
              y: Math.min(band.centerY, band.knobY)
              width: band.trackWidth
              height: Math.abs(band.knobY - band.centerY)
              radius: width / 2
              color: root.accent
            }

            Rectangle {
              anchors.horizontalCenter: parent.horizontalCenter
              y: band.knobY - height / 2
              width: Style.space(11)
              height: Style.space(7)
              radius: height / 2
              color: band.held ? root.accent : root.fg
            }

            Text {
              anchors.horizontalCenter: parent.horizontalCenter
              y: band.trackTop + band.trackHeight + Style.space(2)
              textFormat: Text.PlainText
              text: root.freqLabels[band.index]
              color: root.dim
              font.family: Style.font.family
              font.pixelSize: Style.font.caption
            }

            MouseArea {
              anchors.fill: parent
              anchors.topMargin: band.trackTop - Style.space(4)
              cursorShape: Qt.SizeVerCursor
              preventStealing: true
              onPressed: function(mouse) {
                band.held = true
                root.dragging = true
                band.setFromY(mouse.y + band.trackTop - Style.space(4))
              }
              onPositionChanged: function(mouse) {
                if (pressed)
                  band.setFromY(mouse.y + band.trackTop - Style.space(4))
              }
              onReleased: {
                band.held = false
                root.dragging = false
                root.pushEq()
              }
              onCanceled: {
                band.held = false
                root.dragging = false
              }
            }
          }
        }
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: root.eqRejected ? strings.t("eq.rejected")
          : (root.customEqActive && root.baseName() !== ""
             ? strings.t("eq.onBase").arg(root.baseName())
             : (root.baseName() !== ""
                ? strings.t("eq.base").arg(root.baseName())
                : strings.t("eq.hint")))
        color: root.eqRejected ? root.urgent : root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        visible: root.eqFitError !== ""
        text: strings.t("eq.noBase")
        color: root.urgent
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
      }
    }

    // -- device --------------------------------------------------------------
    Column {
      width: parent.width
      spacing: Style.space(5)
      visible: root.page === 1 && root.connected

      PanelSectionHeader { text: strings.t("device.title"); foreground: root.fg }

      Grid {
        width: parent.width
        columns: 2
        columnSpacing: Style.space(8)
        rowSpacing: Style.space(3)

        Text { textFormat: Text.PlainText; text: strings.t("device.model"); color: root.dim; font.family: Style.font.family; font.pixelSize: Style.font.caption }
        Text { textFormat: Text.PlainText; text: root.modelName || root.backend.deviceName || "—"; color: root.fg; font.family: Style.font.family; font.pixelSize: Style.font.caption; elide: Text.ElideRight }

        Text { textFormat: Text.PlainText; text: strings.t("device.chip"); color: root.dim; font.family: Style.font.family; font.pixelSize: Style.font.caption }
        Text { textFormat: Text.PlainText; text: root.chip || "—"; color: root.fg; font.family: Style.font.family; font.pixelSize: Style.font.caption }

        Text { textFormat: Text.PlainText; text: strings.t("device.firmware"); color: root.dim; font.family: Style.font.family; font.pixelSize: Style.font.caption }
        Text { textFormat: Text.PlainText; text: root.firmware || "—"; color: root.fg; font.family: Style.font.family; font.pixelSize: Style.font.caption }

        Text { textFormat: Text.PlainText; text: strings.t("device.address"); color: root.dim; font.family: Style.font.family; font.pixelSize: Style.font.caption }
        Text { textFormat: Text.PlainText; text: root.address || "—"; color: root.fg; font.family: Style.font.family; font.pixelSize: Style.font.caption }
      }
    }

    // -- options -------------------------------------------------------------
    Column {
      width: parent.width
      spacing: Style.space(5)
      visible: root.page === 1 && root.connected

      PanelSectionHeader { text: strings.t("options.title"); foreground: root.fg }

      Toggle {
        width: parent.width
        label: strings.t("option.wear")
        checked: root.option("wear", 1) === 1
        foreground: root.fg
        accent: root.accent
        onClicked: root.backend.setOption(0x01, checked ? 0 : 1)
      }

      Toggle {
        width: parent.width
        label: strings.t("option.gaming")
        checked: root.option("gaming", 0) === 1
        foreground: root.fg
        accent: root.accent
        onClicked: root.backend.setOption(0x0B, checked ? 0 : 1)
      }

      Text {
        textFormat: Text.PlainText
        text: strings.t("option.headTracking")
        color: root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      ButtonGroup {
        width: parent.width
        options: [
          { value: "1", label: strings.t("head.off") },
          { value: "2", label: strings.t("head.tracked") },
          { value: "3", label: strings.t("head.fixed") }
        ]
        value: String(root.option("headTracking", 1))
        foreground: root.fg
        accent: root.accent
        fontSize: Style.font.caption
        onChanged: function(value) { root.backend.setOption(0x14, parseInt(value)) }
      }

      Toggle {
        width: parent.width
        label: strings.t("option.conversation")
        checked: root.option("conversation", 2) === 1
        foreground: root.fg
        accent: root.accent
        onClicked: root.backend.setOption(0x21, checked ? 2 : 1)
      }

      Text {
        textFormat: Text.PlainText
        text: strings.t("option.endCall")
        color: root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
      }

      ButtonGroup {
        width: parent.width
        options: [
          { value: "0", label: strings.t("endCall.once") },
          { value: "1", label: strings.t("endCall.twice") }
        ]
        value: String(root.option("endCall", 0))
        foreground: root.fg
        accent: root.accent
        fontSize: Style.font.caption
        onChanged: function(value) { root.backend.setOption(0x1A, parseInt(value)) }
      }
    }

    // -- firmware and diagnostics --------------------------------------------
    Column {
      width: parent.width
      spacing: Style.space(5)
      visible: root.page === 1 && root.connected

      PanelSectionHeader { text: strings.t("firmware.title"); foreground: root.fg }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: strings.t("firmware.current").arg(root.firmware || "—")
        color: root.fg
        font.family: Style.font.family
        font.pixelSize: Style.font.bodySmall
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: strings.t("firmware.note")
        color: root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
      }

      Row {
        width: parent.width
        spacing: Style.space(6)

        Button {
          text: strings.t("device.reread")
          foreground: root.fg
          accent: root.accent
          fontSize: Style.font.caption
          horizontalPadding: Style.space(8)
          verticalPadding: Style.space(4)
          onClicked: root.backend.reidentify()
        }

        Button {
          text: strings.t("diag.save")
          foreground: root.fg
          accent: root.accent
          fontSize: Style.font.caption
          horizontalPadding: Style.space(8)
          verticalPadding: Style.space(4)
          onClicked: root.backend.saveDiagnostics()
        }
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        visible: root.backend && root.backend.diagnosticsPath !== ""
        text: root.backend ? root.backend.diagnosticsPath : ""
        color: root.faint
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        elide: Text.ElideMiddle
      }
    }

    // -- connection ----------------------------------------------------------
    PanelSeparator { foreground: root.fg; visible: !root.connected }

    Column {
      width: parent.width
      spacing: Style.space(6)
      visible: !root.connected

      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: root.backend && root.backend.error !== ""
          ? root.backend.error
          : (root.backend && root.backend.devices.length > 0
             ? strings.t("chooseDevice")
             : strings.t("noDevice"))
        color: root.backend && root.backend.error !== "" ? root.urgent : root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
      }

      Button {
        width: parent.width
        text: root.connecting ? strings.t("connecting") : strings.t("connect")
        foreground: root.fg
        accent: root.accent
        selected: true
        enabled: !root.connecting
        opacity: enabled ? 1 : 0.6
        onClicked: root.backend.connectDevice("")
      }

      Column {
        width: parent.width
        spacing: Style.space(3)
        visible: root.backend && root.backend.devices.length > 0

        PanelSectionHeader { text: strings.t("devices"); foreground: root.fg }

        Repeater {
          model: root.backend ? root.backend.devices : []

          delegate: Button {
            required property var modelData
            width: column.width
            leftAlign: true
            text: (modelData.spp ? "󰂱  " : "󰂯  ") + modelData.name
            foreground: root.fg
            accent: root.accent
            fontSize: Style.font.bodySmall
            bordered: true
            onClicked: root.backend.connectDevice(modelData.address)
          }
        }
      }
    }

    Row {
      width: parent.width
      spacing: Style.space(8)
      visible: root.connected

      Text {
        width: parent.width - disconnectButton.implicitWidth - Style.space(8)
        textFormat: Text.PlainText
        text: root.demo ? strings.t("demoHint") : strings.t("footerHint")
        color: root.dim
        font.family: Style.font.family
        font.pixelSize: Style.font.caption
        wrapMode: Text.WordWrap
        anchors.verticalCenter: parent.verticalCenter
      }

      Button {
        id: disconnectButton
        text: root.demo ? strings.t("demo.exit") : strings.t("disconnect")
        foreground: root.fg
        accent: root.accent
        fontSize: Style.font.caption
        horizontalPadding: Style.space(8)
        verticalPadding: Style.space(4)
        onClicked: {
          if (root.demo && root.backend)
            root.backend.demo = false
          else if (root.backend)
            root.backend.disconnectDevice()
        }
      }
    }

    Button {
      width: parent.width
      visible: !root.connected
      text: root.backend && root.backend.demoActive ? strings.t("demo.exit") : strings.t("demo.enter")
      foreground: root.fg
      accent: root.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(8)
      verticalPadding: Style.space(4)
      onClicked: {
        if (!root.backend)
          return
        root.backend.demo = !root.backend.demo
      }
    }
  }
}
