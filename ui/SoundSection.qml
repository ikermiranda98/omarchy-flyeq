import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

Column {
  id: root
  property var controls: null
  width: parent.width
  spacing: Style.space(5)

  PanelSectionHeader {
    text: root.controls ? root.controls.tr.t("sound.title") : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
  }

  ButtonGroup {
    width: parent.width
    options: root.controls ? [
      { value: "0", label: root.controls.tr.t("preset.sl") },
      { value: "1", label: root.controls.tr.t("preset.voice") },
      { value: "2", label: root.controls.tr.t("preset.electric") },
      { value: "3", label: root.controls.tr.t("preset.hifi") },
      { value: "4", label: root.controls.tr.t("preset.bass") }
    ] : []
    value: root.controls && root.controls.preset >= 0 ? String(root.controls.preset) : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    fontSize: Style.font.bodySmall
    onChanged: function(value) { if (root.controls) root.controls.chooseGroup(value) }
  }

  ButtonGroup {
    width: parent.width
    visible: root.controls && root.controls.customSlots.length > 0
    options: root.controls ? root.controls.customSlots.map(function(slot) {
      return { value: String(5 + slot),
               label: root.controls.tr.t("slot." + (slot + 1)) }
    }) : []
    value: root.controls && root.controls.group >= 5 ? String(root.controls.group) : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    fontSize: Style.font.bodySmall
    onChanged: function(value) { if (root.controls) root.controls.chooseGroup(value) }
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    text: root.controls ? root.controls.tr.t("sound.keep") : ""
    color: root.controls ? root.controls.faint : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }
}
