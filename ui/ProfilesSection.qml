pragma ComponentBehavior: Bound

import QtQuick
import qs.Commons
import qs.Ui
import qs.Commons as Commons

Column {
  id: root
  property var controls: null
  property string draftName: ""
  property string shareText: ""
  property bool confirmDelete: false
  width: parent.width
  spacing: Style.space(5)

  Timer {
    id: confirmTimer
    interval: 3500
    onTriggered: root.confirmDelete = false
  }

  Connections {
    target: root.controls
    function onExportJsonChanged() {
      if (root.controls && root.controls.exportJson !== "")
        root.shareText = root.controls.exportJson
    }
    function onActiveProfileChanged() {
      root.confirmDelete = false
      confirmTimer.stop()
      if (root.controls && !nameField.activeFocus && root.draftName === "")
        root.draftName = root.controls.activeProfile
    }
  }

  PanelSectionHeader {
    text: root.controls ? root.controls.tr.t("profiles.title") : ""
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
  }

  Row {
    width: parent.width
    spacing: Style.space(4)

    TextField {
      id: nameField
      width: parent.width - saveButton.width - parent.spacing
      implicitHeight: Style.space(30)
      verticalPadding: Style.space(4)
      text: root.draftName
      placeholderText: root.controls ? root.controls.tr.t("profiles.name") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      onTextChanged: root.draftName = text
    }

    Button {
      id: saveButton
      text: root.controls ? root.controls.tr.t("profiles.save") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(4)
      onClicked: {
        if (root.controls) {
          root.controls.saveProfile(root.draftName)
          root.draftName = ""
        }
      }
    }
  }

  Flow {
    width: parent.width
    spacing: Style.space(3)
    visible: root.controls && root.controls.profileNames.length > 0

    Repeater {
      model: root.controls ? root.controls.profileNames : []

      delegate: Button {
        id: profileButton
        required property string modelData
        text: profileButton.modelData
        selected: root.controls && profileButton.modelData === root.controls.activeProfile
        foreground: root.controls ? root.controls.fg : Commons.Color.foreground
        accent: root.controls ? root.controls.accent : Commons.Color.accent
        fontSize: Style.font.caption
        horizontalPadding: Style.space(6)
        verticalPadding: Style.space(3)
        onClicked: if (root.controls) root.controls.loadProfile(profileButton.modelData)
      }
    }
  }

  Toggle {
    width: parent.width
    label: root.controls ? root.controls.tr.t("profiles.auto") : ""
    description: root.controls ? root.controls.tr.t("profiles.auto.desc") : ""
    checked: root.controls ? root.controls.profileAuto : false
    foreground: root.controls ? root.controls.fg : Commons.Color.foreground
    accent: root.controls ? root.controls.accent : Commons.Color.accent
    onClicked: if (root.controls)
      root.controls.setProfileAuto(!root.controls.profileAuto)
  }

  Flow {
    width: parent.width
    spacing: Style.space(3)

    Button {
      text: root.controls ? root.controls.tr.t("profiles.copy") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(5)
      verticalPadding: Style.space(2)
      onClicked: if (root.controls) root.controls.copyProfile()
    }

    Button {
      text: root.controls ? root.controls.tr.t("profiles.paste") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(5)
      verticalPadding: Style.space(2)
      onClicked: if (root.controls) root.controls.pasteProfile()
    }

    Button {
      text: root.controls ? root.controls.tr.t("profiles.export") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(5)
      verticalPadding: Style.space(2)
      onClicked: if (root.controls) root.controls.exportProfile()
    }

    Button {
      text: root.controls
        ? (root.confirmDelete ? root.controls.tr.t("profiles.delete.confirm")
                              : root.controls.tr.t("profiles.delete"))
        : ""
      foreground: root.controls ? (root.confirmDelete ? root.controls.urgent
                                                      : root.controls.fg)
                                : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(5)
      verticalPadding: Style.space(2)
      enabled: root.controls && root.controls.activeProfile !== ""
      opacity: enabled ? 1 : 0.4
      onClicked: {
        if (!root.controls || root.controls.activeProfile === "")
          return
        if (!root.confirmDelete) {
          root.confirmDelete = true
          confirmTimer.restart()
          return
        }
        root.confirmDelete = false
        confirmTimer.stop()
        root.controls.deleteProfile(root.controls.activeProfile)
      }
    }
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    visible: text !== ""
    text: root.controls ? root.controls.profileStatus : ""
    color: root.controls ? root.controls.dim : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    visible: root.controls && root.controls.exportPath !== ""
    text: root.controls ? root.controls.tr.t("profiles.exported").arg(root.controls.exportPath) : ""
    color: root.controls ? root.controls.faint : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    elide: Text.ElideMiddle
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    text: root.controls ? root.controls.tr.t("profiles.share") : ""
    color: root.controls ? root.controls.dim : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
  }

  Row {
    width: parent.width
    spacing: Style.space(4)

    TextField {
      id: shareField
      width: parent.width - importButton.width - parent.spacing
      implicitHeight: Style.space(30)
      verticalPadding: Style.space(4)
      text: root.shareText
      placeholderText: root.controls ? root.controls.tr.t("profiles.share.placeholder") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      onTextChanged: root.shareText = text
    }

    Button {
      id: importButton
      text: root.controls ? root.controls.tr.t("profiles.import") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      fontSize: Style.font.caption
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(4)
      onClicked: {
        if (root.controls && root.shareText !== "")
          root.controls.importProfileText(root.shareText)
      }
    }
  }
}
