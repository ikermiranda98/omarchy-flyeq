pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

Column {
  id: root
  property var controls: null
  width: parent.width
  spacing: Style.space(5)

  function rssiText() {
    if (!root.controls || !root.controls.rssi)
      return ""
    var r = root.controls.rssi
    var quality = r >= -55 ? "excellent" : r >= -67 ? "good" : r >= -78 ? "fair" : "weak"
    return r + " dBm · " + root.controls.tr.t("rssi." + quality)
  }

  PanelSectionHeader {
    text: root.controls ? root.controls.tr.t("device.title") : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
  }

  Column {
    width: parent.width
    spacing: Style.space(3)

    Repeater {
      model: root.controls ? [
        { label: root.controls.tr.t("device.model"),
          value: root.controls.modelName || root.controls.backend.deviceName || "—" },
        { label: root.controls.tr.t("device.chip"),
          value: root.controls.chip || "—" },
        { label: root.controls.tr.t("device.firmware"),
          value: root.controls.firmware || "—" },
        { label: root.controls.tr.t("device.address"),
          value: root.controls.address || "—" },
        { label: root.controls.tr.t("device.codec"),
          value: root.controls.codec || "—" },
        { label: root.controls.tr.t("device.signal"),
          value: root.rssiText() || "—" },
        { label: root.controls.tr.t("device.stream"),
          value: root.controls.tr.t(root.controls.audioPlaying
                                     ? "device.playing" : "device.idle"),
          accent: root.controls.audioPlaying }
      ] : []

      delegate: Row {
        id: infoRow
        required property var modelData
        width: root.width
        spacing: Style.space(8)

        Text {
          width: Style.space(78)
          textFormat: Text.PlainText
          text: infoRow.modelData.label
          color: root.controls ? root.controls.dim : Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Text {
          width: Math.max(0, infoRow.width - Style.space(78) - infoRow.spacing)
          textFormat: Text.PlainText
          text: infoRow.modelData.value
          color: root.controls && infoRow.modelData.accent
            ? root.controls.accent
            : (root.controls ? root.controls.fg : Commons.Color.foreground)
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
        }
      }
    }
  }

  PanelSectionHeader {
    text: root.controls ? root.controls.tr.t("options.title") : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
  }

  Toggle {
    width: parent.width
    label: root.controls ? root.controls.tr.t("option.wear") : ""
    checked: root.controls ? root.controls.option("wear", 1) === 1 : false
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    onClicked: if (root.controls)
      root.controls.backend.setOption(0x01, checked ? 0 : 1)
  }

  Toggle {
    width: parent.width
    label: root.controls ? root.controls.tr.t("option.gaming") : ""
    checked: root.controls ? root.controls.option("gaming", 0) === 1 : false
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    onClicked: if (root.controls)
      root.controls.backend.setOption(0x0B, checked ? 0 : 1)
  }

  Text {
    textFormat: Text.PlainText
    text: root.controls ? root.controls.tr.t("option.headTracking") : ""
    color: root.controls ? root.controls.dim : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  ButtonGroup {
    width: parent.width
    options: root.controls ? [
      { value: "1", label: root.controls.tr.t("head.off") },
      { value: "2", label: root.controls.tr.t("head.tracked") },
      { value: "3", label: root.controls.tr.t("head.fixed") }
    ] : []
    value: root.controls ? String(root.controls.option("headTracking", 1)) : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    fontSize: Style.font.caption
    onChanged: function(value) {
      if (root.controls)
        root.controls.backend.setOption(0x14, parseInt(value))
    }
  }

  Toggle {
    width: parent.width
    label: root.controls ? root.controls.tr.t("option.conversation") : ""
    checked: root.controls ? root.controls.option("conversation", 2) === 1 : false
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    onClicked: if (root.controls)
      root.controls.backend.setOption(0x21, checked ? 2 : 1)
  }

  Text {
    textFormat: Text.PlainText
    text: root.controls ? root.controls.tr.t("option.endCall") : ""
    color: root.controls ? root.controls.dim : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  ButtonGroup {
    width: parent.width
    options: root.controls ? [
      { value: "0", label: root.controls.tr.t("endCall.once") },
      { value: "1", label: root.controls.tr.t("endCall.twice") }
    ] : []
    value: root.controls ? String(root.controls.option("endCall", 0)) : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    fontSize: Style.font.caption
    onChanged: function(value) {
      if (root.controls)
        root.controls.backend.setOption(0x1A, parseInt(value))
    }
  }

  PanelSectionHeader {
    text: root.controls ? root.controls.tr.t("firmware.title") : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    text: root.controls ? root.controls.tr.t("firmware.current").arg(root.controls.firmware || "—") : ""
    color: root.controls ? root.controls.fg : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.bodySmall
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    text: root.controls ? root.controls.tr.t("firmware.note") : ""
    color: root.controls ? root.controls.dim : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }

  Flow {
    width: parent.width
    spacing: Style.space(3)

    Button {
      text: root.controls ? root.controls.tr.t("device.reread") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(5)
      verticalPadding: Style.space(2)
      onClicked: if (root.controls) root.controls.backend.reidentify()
    }

    Button {
      text: root.controls
        ? (root.controls.backupBusy ? root.controls.tr.t("device.backingUp")
                                    : root.controls.tr.t("device.backup"))
        : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(5)
      verticalPadding: Style.space(2)
      enabled: root.controls && !root.controls.backupBusy
      opacity: enabled ? 1 : 0.5
      onClicked: if (root.controls) root.controls.backend.backupDevice()
    }

    Button {
      text: root.controls ? root.controls.tr.t("diag.save") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(5)
      verticalPadding: Style.space(2)
      onClicked: if (root.controls) root.controls.backend.saveDiagnostics()
    }
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    visible: root.controls && root.controls.profileStatus !== ""
    text: root.controls ? root.controls.profileStatus : ""
    color: root.controls ? root.controls.dim : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    visible: root.controls && root.controls.diagnosticsPath !== ""
    text: root.controls ? root.controls.tr.t("diag.saved").arg(root.controls.diagnosticsPath) : ""
    color: root.controls ? root.controls.faint : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    elide: Text.ElideMiddle
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    visible: root.controls && root.controls.backupPath !== ""
    text: root.controls ? root.controls.tr.t("device.backedUp").arg(root.controls.backupPath) : ""
    color: root.controls ? root.controls.faint : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    elide: Text.ElideMiddle
  }
}
