import QtQuick
import qs.Commons
import qs.Commons as Commons

Item {
  id: root
  property var controls: null
  property color foreground: controls ? controls.fg : Commons.Color.foreground
  property color accent: controls ? controls.accent : Commons.Color.accent
  property color faint: controls ? controls.faint : "transparent"
  property color dim: controls ? controls.dim : Commons.Color.foreground

  implicitHeight: Style.space(70)

  Canvas {
    id: canvas
    anchors.fill: parent
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    Component.onCompleted: requestPaint()

    Connections {
      target: root.controls
      function onCurveDbChanged() { canvas.requestPaint() }
      function onCurveBaseDbChanged() { canvas.requestPaint() }
    }

    onPaint: {
      var ctx = getContext("2d")
      var w = width
      var h = height
      if (w <= 0 || h <= 0)
        return
      ctx.clearRect(0, 0, w, h)

      var hz = root.controls ? root.controls.curveHz : []
      var db = root.controls ? root.controls.curveDb : []
      var base = root.controls ? root.controls.curveBaseDb : []
      var pad = Style.space(4)
      var plotW = w - pad * 2
      var plotH = h - pad * 2
      var fMin = 20
      var fMax = 20000

      function xFor(f) {
        return pad + Math.log(f / fMin) / Math.log(fMax / fMin) * plotW
      }
      function yFor(v, lo, hi) {
        return pad + (hi - v) / (hi - lo) * plotH
      }

      var all = db.concat(base)
      var lo = -6
      var hi = 6
      if (all.length > 0) {
        lo = Math.min.apply(null, all)
        hi = Math.max.apply(null, all)
        let padDb = Math.max(2, (hi - lo) * 0.15)
        lo -= padDb
        hi += padDb
        if (hi - lo < 8) {
          let mid = (hi + lo) / 2
          lo = mid - 4
          hi = mid + 4
        }
      }

      ctx.lineWidth = 1
      ctx.strokeStyle = Qt.rgba(root.dim.r, root.dim.g, root.dim.b, 0.18)
      var gridF = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
      for (let i = 0; i < gridF.length; i++) {
        let gx = xFor(gridF[i])
        ctx.beginPath()
        ctx.moveTo(gx, pad)
        ctx.lineTo(gx, h - pad)
        ctx.stroke()
      }

      ctx.strokeStyle = Qt.rgba(root.dim.r, root.dim.g, root.dim.b, 0.35)
      ctx.beginPath()
      ctx.moveTo(pad, yFor(0, lo, hi))
      ctx.lineTo(w - pad, yFor(0, lo, hi))
      ctx.stroke()

      function draw(values, color, widthPx) {
        if (!values || values.length < 2)
          return
        ctx.beginPath()
        ctx.lineWidth = widthPx
        ctx.strokeStyle = color
        for (let j = 0; j < values.length; j++) {
          let px = xFor(hz[j] || (fMin * Math.pow(fMax / fMin, j / (values.length - 1))))
          let py = yFor(values[j], lo, hi)
          if (j === 0)
            ctx.moveTo(px, py)
          else
            ctx.lineTo(px, py)
        }
        ctx.stroke()
      }

      draw(base, Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.30),
           Style.space(1))
      draw(db, root.accent, Math.max(1, Style.space(2)))

      ctx.fillStyle = Qt.rgba(root.dim.r, root.dim.g, root.dim.b, 0.65)
      ctx.font = Math.max(9, Style.font.caption * 0.8) + "px " + Style.font.family
      ctx.fillText("20", pad, h - 1)
      ctx.fillText("100", xFor(100), h - 1)
      ctx.fillText("1k", xFor(1000), h - 1)
      ctx.fillText("10k", xFor(10000), h - 1)
    }
  }
}
