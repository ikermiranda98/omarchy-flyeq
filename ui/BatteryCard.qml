pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

Row {
  id: root
  property var controls: null
  spacing: Style.space(6)

  Repeater {
    model: root.controls && root.controls.battery ? [
      { label: root.controls.tr.t("battery.left"), value: root.controls.battery.left,
        charging: root.controls.battery.leftCharging },
      { label: root.controls.tr.t("battery.right"), value: root.controls.battery.right,
        charging: root.controls.battery.rightCharging },
      { label: root.controls.tr.t("battery.case"), value: root.controls.battery.case,
        charging: root.controls.battery.caseCharging }
    ] : []

    delegate: BorderSurface {
      id: card
      required property var modelData
      width: (root.width - Style.space(12)) / 3
      height: Style.space(44)
      radius: Style.cornerRadius
      color: root.controls ? Style.normalFillFor(root.controls.fg, root.controls.accent) : "transparent"
      borderSpec: Border.controlSpec("normal",
                                    root.controls ? root.controls.fg : Commons.Color.foreground,
                                    root.controls ? root.controls.accent : Commons.Color.accent)

      Column {
        anchors.centerIn: parent
        spacing: Style.space(2)

        Row {
          anchors.horizontalCenter: parent.horizontalCenter
          spacing: Style.space(3)

          Text {
            textFormat: Text.PlainText
            text: card.modelData.label
            color: root.controls ? root.controls.dim : Commons.Color.foreground
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }
          Text {
            textFormat: Text.PlainText
            text: card.modelData.charging ? "󰂄" : ""
            color: root.controls ? root.controls.accent : Commons.Color.accent
            visible: text !== ""
            font.family: Style.font.family
            font.pixelSize: Style.font.caption
          }
        }

        Text {
          anchors.horizontalCenter: parent.horizontalCenter
          textFormat: Text.PlainText
          text: Commons.I18n.formatNumber(card.modelData.value) + " %"
          color: root.controls ? root.controls.fg : Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
        }

        Rectangle {
          anchors.horizontalCenter: parent.horizontalCenter
          width: Style.space(46)
          height: Style.space(3)
          radius: height / 2
          color: root.controls ? root.controls.faint : "transparent"

          Rectangle {
            width: parent.width * Math.max(0, Math.min(1, card.modelData.value / 100))
            height: parent.height
            radius: parent.radius
            color: card.modelData.value <= 15
              ? (root.controls ? root.controls.urgent : Commons.Color.urgent)
              : (root.controls ? root.controls.accent : Commons.Color.accent)
          }
        }
      }
    }
  }
}
