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
    text: root.controls ? root.controls.tr.t("noise.title") : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
  }

  ButtonGroup {
    width: parent.width
    options: root.controls ? [
      { value: "off", label: root.controls.tr.t("noise.off") },
      { value: "anc", label: root.controls.tr.t("noise.anc") },
      { value: "transparency", label: root.controls.tr.t("noise.transparency") },
      { value: "adaptive", label: root.controls.tr.t("noise.adaptive") }
    ] : []
    value: root.controls ? root.controls.noise : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    fontSize: Style.font.bodySmall
    onChanged: function(value) { if (root.controls) root.controls.backend.setNoise(value) }
  }

  Column {
    width: parent.width
    spacing: Style.space(3)
    visible: root.controls && (root.controls.noise === "anc"
                               || root.controls.noise === "adaptive")

    Text {
      textFormat: Text.PlainText
      text: root.controls ? root.controls.tr.t("noise.filter") : ""
      color: root.controls ? root.controls.dim : Commons.Color.foreground
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }

    ButtonGroup {
      width: parent.width
      options: root.controls ? [
        { value: "1", label: root.controls.tr.t("noise.filter.traffic") },
        { value: "2", label: root.controls.tr.t("noise.filter.indoor") },
        { value: "3", label: root.controls.tr.t("noise.filter.meditation") }
      ] : []
      value: root.controls ? String(root.controls.option("ancFilter", 1)) : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      onChanged: function(value) {
        if (root.controls)
          root.controls.backend.setOption(0x08, parseInt(value))
      }
    }

    Text {
      width: parent.width
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      text: root.controls ? root.controls.tr.t("noise.filter.hint") : ""
      color: root.controls ? root.controls.dim : Commons.Color.foreground
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
    }
  }

  Column {
    width: parent.width
    spacing: Style.space(3)
    visible: root.controls && root.controls.noise !== "off"

    Toggle {
      width: parent.width
      label: root.controls ? root.controls.tr.t("option.wind") : ""
      description: root.controls ? root.controls.tr.t("option.wind.desc") : ""
      checked: root.controls ? root.controls.option("wind", 1) === 1 : false
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      onClicked: if (root.controls)
        root.controls.backend.setOption(0x10, checked ? 0 : 1)
    }

    Text {
      textFormat: Text.PlainText
      text: root.controls ? root.controls.tr.t("option.windSensitivity") : ""
      color: root.controls ? root.controls.dim : Commons.Color.foreground
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
      visible: root.controls && root.controls.option("wind", 1) === 1
    }

    ButtonGroup {
      width: parent.width
      visible: root.controls && root.controls.option("wind", 1) === 1
      options: root.controls ? [
        { value: "0", label: root.controls.tr.t("wind.low") },
        { value: "1", label: root.controls.tr.t("wind.medium") },
        { value: "2", label: root.controls.tr.t("wind.high") }
      ] : []
      value: root.controls ? String(root.controls.option("windSensitivity", 1)) : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      onChanged: function(value) {
        if (root.controls)
          root.controls.backend.setOption(0x16, parseInt(value))
      }
    }
  }
}
