// Small inline-SVG line charts for the macro and fundamentals tiles. Exposed as the `Sparkline` global.
// One series, a 2px line, a dashed zero line when the data crosses zero, and a hover crosshair
// that reports the point under the cursor through onHover(point | null).
var Sparkline = (function () {
  const NS = "http://www.w3.org/2000/svg";
  const HEIGHT = 56;
  const PAD = 4;

  function svgEl(tag, attrs) {
    const node = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    return node;
  }

  function draw(box, points, onHover) {
    const width = box.clientWidth;
    box.replaceChildren();
    if (!width || points.length < 2) return;

    const values = points.map((p) => p.value);
    let min = Math.min(...values), max = Math.max(...values);
    if (min === max) { min -= 1; max += 1; }
    const x = (i) => (i / (points.length - 1)) * width;
    const y = (v) => PAD + (1 - (v - min) / (max - min)) * (HEIGHT - 2 * PAD);

    const svg = svgEl("svg", { width, height: HEIGHT, viewBox: `0 0 ${width} ${HEIGHT}`, class: "spark-svg" });
    if (min < 0 && max > 0) {
      svg.append(svgEl("line", { x1: 0, x2: width, y1: y(0), y2: y(0), class: "spark-zero" }));
    }
    const d = points.map((p, i) => (i ? "L" : "M") + x(i).toFixed(1) + " " + y(p.value).toFixed(1)).join("");
    svg.append(svgEl("path", { d, class: "spark-line" }));
    const cross = svgEl("line", { y1: 0, y2: HEIGHT, class: "spark-cross", visibility: "hidden" });
    const dot = svgEl("circle", { r: 4, class: "spark-dot", visibility: "hidden" });
    svg.append(cross, dot);
    box.append(svg);

    function show(clientX) {
      const rect = svg.getBoundingClientRect();
      const i = Math.round(((clientX - rect.left) / rect.width) * (points.length - 1));
      const p = points[Math.max(0, Math.min(points.length - 1, i))];
      const px = x(points.indexOf(p));
      cross.setAttribute("x1", px);
      cross.setAttribute("x2", px);
      dot.setAttribute("cx", px);
      dot.setAttribute("cy", y(p.value));
      cross.setAttribute("visibility", "visible");
      dot.setAttribute("visibility", "visible");
      onHover(p);
    }
    function hide() {
      cross.setAttribute("visibility", "hidden");
      dot.setAttribute("visibility", "hidden");
      onHover(null);
    }
    svg.addEventListener("pointermove", (e) => show(e.clientX));
    svg.addEventListener("pointerdown", (e) => show(e.clientX));
    svg.addEventListener("pointerleave", hide);
  }

  // Draws into `box` and redraws when the box is resized.
  function render(box, points, onHover) {
    draw(box, points, onHover);
    new ResizeObserver(() => draw(box, points, onHover)).observe(box);
  }

  return { render };
})();
