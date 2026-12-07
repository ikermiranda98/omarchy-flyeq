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

  Row {
    width: parent.width

    PanelSectionHeader {
      id: eqHeader
      text: root.controls ? root.controls.tr.t("eq.title") : ""
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      anchors.verticalCenter: parent.verticalCenter
    }

    Item {
      width: Math.max(0, parent.width - eqTools.width - eqHeader.implicitWidth)
      height: 1
    }

    Row {
      id: eqTools
      spacing: Style.space(3)
      anchors.verticalCenter: parent.verticalCenter

      Button {
        text: root.controls ? root.controls.tr.t("eq.undo") : ""
        foreground: root.controls ? root.controls.fg : Commons.Color.foreground
        accent: root.controls ? root.controls.accent : Commons.Color.accent
        fontSize: Style.font.caption
        horizontalPadding: Style.space(5)
        verticalPadding: Style.space(2)
        enabled: root.controls && root.controls.undoAvailable
        opacity: enabled ? 1 : 0.4
        onClicked: if (root.controls) root.controls.undo()
      }

      Button {
        text: "A/B"
        selected: root.controls && root.controls.abActive
        foreground: root.controls ? root.controls.fg : Commons.Color.foreground
        accent: root.controls ? root.controls.accent : Commons.Color.accent
        fontSize: Style.font.caption
        horizontalPadding: Style.space(5)
        verticalPadding: Style.space(2)
        onClicked: if (root.controls) root.controls.toggleAB()
      }

      Button {
        text: root.controls ? root.controls.tr.t("eq.flat") : ""
        foreground: root.controls ? root.controls.fg : Commons.Color.foreground
        accent: root.controls ? root.controls.accent : Commons.Color.accent
        fontSize: Style.font.caption
        horizontalPadding: Style.space(5)
        verticalPadding: Style.space(2)
        onClicked: if (root.controls) root.controls.flatten()
      }
    }
  }

  EqGraph {
    width: parent.width
    controls: root.controls
  }

  Row {
    id: sliderRow
    width: parent.width
    spacing: Style.space(2)

    Repeater {
      model: root.controls ? root.controls.freqs.length : 0

      delegate: Item {
        id: band
        required property int index
        readonly property real value: root.controls ? (root.controls.gains[index] || 0) : 0
        property bool held: false

        readonly property real trackTop: Style.space(10)
        readonly property real trackHeight: Style.space(86)
        readonly property real trackWidth: Style.space(4)
        readonly property real centerY: trackTop + trackHeight / 2
        readonly property real knobY: trackTop + (1 - (value + 12) / 24) * trackHeight

        width: (sliderRow.width - sliderRow.spacing * (root.controls ? root.controls.freqs.length - 1 : 0))
               / Math.max(1, root.controls ? root.controls.freqs.length : 1)
        height: trackTop + trackHeight + Style.space(16)

        function setFromY(y) {
          if (!root.controls)
            return
          var next = 12 - ((y - trackTop) / trackHeight) * 24
          next = Math.round(Math.max(-12, Math.min(12, next)) * 10) / 10
          root.controls.setGain(band.index, next)
        }

        Text {
          anchors.horizontalCenter: parent.horizontalCenter
          y: 0
          textFormat: Text.PlainText
          text: (band.value > 0 ? "+" : "") + Commons.I18n.formatNumber(band.value, 0)
          color: root.controls ? root.controls.accent : Commons.Color.accent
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
          color: root.controls ? root.controls.faint : "transparent"
        }

        Rectangle {
          anchors.horizontalCenter: parent.horizontalCenter
          y: band.centerY
          width: band.trackWidth
          height: 1
          color: Qt.rgba((root.controls ? root.controls.fg.r : 1),
                         (root.controls ? root.controls.fg.g : 1),
                         (root.controls ? root.controls.fg.b : 1), 0.45)
        }

        Rectangle {
          anchors.horizontalCenter: parent.horizontalCenter
          y: Math.min(band.centerY, band.knobY)
          width: band.trackWidth
          height: Math.abs(band.knobY - band.centerY)
          radius: width / 2
          color: root.controls ? root.controls.accent : Commons.Color.accent
        }

        Rectangle {
          anchors.horizontalCenter: parent.horizontalCenter
          y: band.knobY - height / 2
          width: Style.space(11)
          height: Style.space(7)
          radius: height / 2
          color: band.held
            ? (root.controls ? root.controls.accent : Commons.Color.accent)
            : (root.controls ? root.controls.fg : Commons.Color.foreground)
        }

        Text {
          anchors.horizontalCenter: parent.horizontalCenter
          y: band.trackTop + band.trackHeight + Style.space(2)
          textFormat: Text.PlainText
          text: root.controls ? root.controls.freqLabels[band.index] : ""
          color: root.controls ? root.controls.dim : Commons.Color.foreground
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
            if (root.controls) {
              root.controls.dragging = true
              root.controls.beginEdit(band.index)
            }
            band.setFromY(mouse.y + band.trackTop - Style.space(4))
            if (root.controls)
              root.controls.schedulePush()
          }
          onPositionChanged: function(mouse) {
            if (pressed) {
              band.setFromY(mouse.y + band.trackTop - Style.space(4))
              if (root.controls)
                root.controls.schedulePush()
            }
          }
          onReleased: function(mouse) {
            band.held = false
            if (root.controls) {
              // Apply the exact release position, not whatever the last move
              // event delivered.
              band.setFromY(mouse.y + band.trackTop - Style.space(4))
              root.controls.pushEq(true)
              root.controls.localEdit = true
              root.controls.dragging = false
            }
          }
          onCanceled: {
            band.held = false
            if (root.controls) {
              root.controls.pushEq(true)
              root.controls.localEdit = true
              root.controls.dragging = false
            }
          }
          onDoubleClicked: {
            if (root.controls)
              root.controls.resetBand(band.index)
          }
        }
      }
    }
  }

  Row {
    width: parent.width
    spacing: Style.space(6)
    visible: root.controls !== null

    Text {
      textFormat: Text.PlainText
      text: root.controls
        ? root.controls.tr.t("eq.band").arg(root.controls.freqLabels[root.controls.selectedBand])
        : ""
      color: root.controls ? root.controls.dim : Commons.Color.foreground
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
      anchors.verticalCenter: parent.verticalCenter
    }

    NumberField {
      from: -12
      to: 12
      stepSize: 1
      value: root.controls ? Math.round(root.controls.gains[root.controls.selectedBand] || 0) : 0
      foreground: root.controls ? root.controls.fg : Commons.Color.foreground
      accent: root.controls ? root.controls.accent : Commons.Color.accent
      hasCursor: false
      onModified: function(value) {
        if (root.controls) {
          root.controls.setGain(root.controls.selectedBand, value)
          root.controls.pushEq()
        }
      }
    }

    Text {
      textFormat: Text.PlainText
      text: "dB"
      color: root.controls ? root.controls.dim : Commons.Color.foreground
      font.family: Style.font.family
      font.pixelSize: Style.font.caption
      anchors.verticalCenter: parent.verticalCenter
    }
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    text: !root.controls ? ""
      : root.controls.eqRejected ? root.controls.tr.t("eq.rejected")
      : (root.controls.customEqActive && root.controls.baseName() !== ""
         ? root.controls.tr.t("eq.onBase").arg(root.controls.baseName())
         : (root.controls.baseName() !== ""
            ? root.controls.tr.t("eq.base").arg(root.controls.baseName())
            : root.controls.tr.t("eq.hint")))
    color: root.controls && root.controls.eqRejected
      ? root.controls.urgent
      : (root.controls ? root.controls.dim : Commons.Color.foreground)
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    visible: root.controls && root.controls.eqFitError !== ""
    text: root.controls ? root.controls.tr.t("eq.noBase") : ""
    color: root.controls ? root.controls.urgent : Commons.Color.urgent
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }

  Text {
    width: parent.width
    textFormat: Text.PlainText
    visible: root.controls && root.controls.audioPlaying === false
    text: root.controls ? root.controls.tr.t("eq.pending") : ""
    color: root.controls ? root.controls.faint : Commons.Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
  }
}
