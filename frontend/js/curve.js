// Inline-SVG yield curve: one line per date across evenly spaced maturities. Exposed as the `YieldChart` global.
// The first series is the headline (accent); the rest are grey comparisons told apart by dash, not just color.
// Hover snaps a crosshair to the nearest maturity and reports its index through onHover(index | null).
var YieldChart = (function () {
  const NS = "http://www.w3.org/2000/svg";
  const HEIGHT = 140;
  const PAD = { top: 8, right: 8, bottom: 18, left: 34 };

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // series: [{values: [pct | null per maturity], cls}]
  function draw(box, labels, series, onHover) {
    const width = box.clientWidth;
    box.replaceChildren();
    if (!width || labels.length < 2) return;

    const all = series.flatMap((s) => s.values).filter((v) => v !== null);
    let min = Math.floor(Math.min(...all) * 2) / 2, max = Math.ceil(Math.max(...all) * 2) / 2;
    if (min === max) max += 0.5;
    const plotW = width - PAD.left - PAD.right, plotH = HEIGHT - PAD.top - PAD.bottom;
    const x = (i) => PAD.left + (i / (labels.length - 1)) * plotW;
    const y = (v) => PAD.top + (1 - (v - min) / (max - min)) * plotH;

    const svg = svgEl("svg", { width, height: HEIGHT, viewBox: `0 0 ${width} ${HEIGHT}`, class: "curve-svg" });
    const step = max - min > 2 ? 1 : 0.5;
    for (let v = min; v <= max + 1e-9; v += step) {
      svg.append(svgEl("line", { x1: PAD.left, x2: width - PAD.right, y1: y(v), y2: y(v), class: "curve-grid" }),
                 svgEl("text", { x: PAD.left - 6, y: y(v) + 3, "text-anchor": "end", class: "curve-axis" },
                       v.toFixed(step < 1 ? 1 : 0) + "%"));
    }
    labels.forEach((label, i) => {
      // Every label fits on a wide panel; on a narrow one keep every other.
      if (plotW / labels.length < 26 && i % 2) return;
      svg.append(svgEl("text", { x: x(i), y: HEIGHT - 4, "text-anchor": "middle", class: "curve-axis" }, label));
    });
    // Comparisons first so the headline line is drawn on top.
    series.slice().reverse().forEach((s) => {
      let d = "", pen = "M";
      s.values.forEach((v, i) => {
        if (v === null) { pen = "M"; return; }
        d += pen + x(i).toFixed(1) + " " + y(v).toFixed(1);
        pen = "L";
      });
      svg.append(svgEl("path", { d, class: "curve-line " + s.cls }));
    });

    const cross = svgEl("line", { y1: PAD.top, y2: PAD.top + plotH, class: "spark-cross", visibility: "hidden" });
    const dots = series.map((s) => svgEl("circle", { r: 4, class: "curve-dot " + s.cls, visibility: "hidden" }));
    svg.append(cross, ...dots);
    box.append(svg);

    function show(clientX) {
      const rect = svg.getBoundingClientRect();
      const i = Math.max(0, Math.min(labels.length - 1, Math.round((clientX - rect.left - PAD.left) / plotW *
                                                                   (labels.length - 1))));
      cross.setAttribute("x1", x(i));
      cross.setAttribute("x2", x(i));
      cross.setAttribute("visibility", "visible");
      series.forEach((s, k) => {
        const v = s.values[i];
        dots[k].setAttribute("visibility", v === null ? "hidden" : "visible");
        if (v !== null) { dots[k].setAttribute("cx", x(i)); dots[k].setAttribute("cy", y(v)); }
      });
      onHover(i);
    }
    function hide() {
      cross.setAttribute("visibility", "hidden");
      dots.forEach((dot) => dot.setAttribute("visibility", "hidden"));
      onHover(null);
    }
    svg.addEventListener("pointermove", (e) => show(e.clientX));
    svg.addEventListener("pointerdown", (e) => show(e.clientX));
    svg.addEventListener("pointerleave", hide);
  }

  // Draws into `box` and redraws when the box is resized.
  function render(box, labels, series, onHover) {
    draw(box, labels, series, onHover);
    new ResizeObserver(() => draw(box, labels, series, onHover)).observe(box);
  }

  return { render };
})();
