pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

Column {
  id: root
  property var controls: null
  width: parent.width
  spacing: Style.space(6)

  PanelSeparator {
    width: parent.width
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
  }

  function errorText() {
    if (!root.controls)
      return ""
    if (root.controls.backend.errorKind === "busy-control")
      return root.controls.tr.t("error.busyControl")
    if (root.controls.backend.errorKind === "no-device")
      return root.controls.tr.t("error.noDevice")
    return root.controls.backend.error
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    text: !root.controls ? ""
      : root.controls.backend.error !== "" ? errorText()
      : (root.controls.backend.devices.length > 0
         ? root.controls.tr.t("chooseDevice")
         : root.controls.tr.t("noDevice"))
    color: root.controls && root.controls.backend.error !== ""
      ? root.controls.urgent
      : (root.controls ? root.controls.dim : Commons.Color.foreground)
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    text: root.controls ? root.controls.tr.t("firstRun") : ""
    visible: root.controls && root.controls.backend.devices.length === 0
    color: root.controls ? root.controls.faint : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }

  Row {
    width: parent.width
    spacing: Style.space(4)

    Button {
      width: (parent.width - parent.spacing) / 2
      text: root.controls && root.controls.connecting
        ? root.controls.tr.t("connecting") : root.controls ? root.controls.tr.t("connect") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      selected: true
      enabled: root.controls && !root.controls.connecting
      opacity: enabled ? 1 : 0.6
      onClicked: if (root.controls) root.controls.backend.connectDevice("")
    }

    Button {
      width: (parent.width - parent.spacing) / 2
      text: root.controls ? root.controls.tr.t("reconnect") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      enabled: root.controls && !root.controls.connecting
      opacity: enabled ? 1 : 0.6
      onClicked: if (root.controls) root.controls.backend.reconnect()
    }
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    visible: root.controls && root.controls.connected
    text: root.controls ? root.controls.tr.t("conn.multipoint") : ""
    color: root.controls ? root.controls.faint : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }

  Column {
    width: parent.width
    spacing: Style.space(3)
    visible: root.controls && root.controls.backend.devices.length > 0

    PanelSectionHeader {
      text: root.controls ? root.controls.tr.t("devices") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    }

    Repeater {
      model: root.controls ? root.controls.backend.devices : []

      delegate: Button {
        id: deviceButton
        required property var modelData
        width: root.width
        leftAlign: true
        text: (deviceButton.modelData.spp ? "󰂱  " : "󰂯  ") + deviceButton.modelData.name
               + (deviceButton.modelData.connected ? "  ·  " + root.controls.tr.t("connected") : "")
        foreground: root.controls ? root.controls.fg : Commons.Color.foreground
        accent: root.controls ? root.controls.accent : Commons.Color.accent
        fontSize: Style.font.bodySmall
        bordered: true
        onClicked: if (root.controls) root.controls.backend.connectDevice(deviceButton.modelData.address)
      }
    }
  }

  Button {
    width: parent.width
    text: root.controls && root.controls.demo
      ? root.controls.tr.t("demo.exit") : root.controls ? root.controls.tr.t("demo.enter") : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    fontSize: Style.font.caption
    horizontalPadding: Style.space(8)
    verticalPadding: Style.space(4)
    onClicked: {
      if (!root.controls)
        return
      if (root.controls.demo)
        root.controls.exitDemo()
      else
        root.controls.enterDemo()
    }
  }
}
