import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

Item {
  id: root
  property var controls: null
  implicitHeight: row.implicitHeight

  Row {
    id: row
    width: parent.width
    spacing: Style.space(10)

    BorderSurface {
      id: badge
      width: Style.space(44)
      height: Style.space(44)
      radius: Style.cornerRadius
      color: root.controls ? Style.normalFillFor(root.controls.fg, root.controls.accent) : "transparent"
      borderSpec: Border.controlSpec("normal", root.controls ? root.controls.fg : Commons.Color.foreground,
                                    root.controls ? root.controls.accent : Commons.Color.accent)

      Text {
        anchors.centerIn: parent
        textFormat: Text.PlainText
        text: "󱡏"
        color: root.controls ? root.controls.fg : Commons.Color.foreground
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
        text: root.controls ? root.controls.tr.t("title") : "FlyEQ"
        color: root.controls ? root.controls.fg : Commons.Color.foreground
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
          color: !root.controls ? Commons.Color.accent
            : root.controls.connected ? root.controls.accent
            : root.controls.connecting ? Commons.Color.warning
            : root.controls.faint
        }

        Text {
          textFormat: Text.PlainText
          text: !root.controls ? ""
            : root.controls.connecting ? root.controls.tr.t("status.connecting")
            : root.controls.demo ? root.controls.tr.t("status.demo")
            : root.controls.connected ? (root.controls.backend.deviceName || root.controls.tr.t("status.connected"))
            : root.controls.tr.t("status.disconnected")
          color: root.controls ? root.controls.dim : Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
          width: parent.width - Style.space(12)
          anchors.verticalCenter: parent.verticalCenter
        }
      }

      Text {
        textFormat: Text.PlainText
        visible: root.controls && root.controls.connected
                 && (root.controls.chip !== "" || root.controls.firmware !== "")
        text: root.controls
              ? (root.controls.chip !== "" ? root.controls.chip : "?")
                + (root.controls.firmware !== "" ? " · " + root.controls.firmware : "")
              : ""
        color: root.controls ? root.controls.faint : Commons.Color.foreground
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
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      tooltipText: root.controls ? root.controls.tr.t("refresh") : ""
      enabled: root.controls && root.controls.connected
      opacity: enabled ? 1 : 0.4
      onClicked: if (root.controls) root.controls.backend.refresh()
    }
  }
}
