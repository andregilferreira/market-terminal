// Price chart built on TradingView Lightweight Charts (`LightweightCharts` global). Exposed as `PriceChart`.
// Moving averages draw on the main chart. RSI gets its own small chart below (v4 has no panes), kept in step
// with the main one by syncing their visible logical ranges.
var PriceChart = (function () {
  const MAS = [["ma20", 20, "--ma-fast"], ["ma50", 50, "--ma-mid"], ["ma200", 200, "--ma-slow"]];
  const SCALE_WIDTH = 72;  // same price-scale width on both charts so their plots line up

  let chart, candles, volume, onHover;
  let rsiBox, rsiChart, rsiSeries, rsiGuides = [];
  const maSeries = {};
  let lastBars = [];
  let enabled = {};
  let values = {};  // indicator key -> array aligned with lastBars

  function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function themeOptions() {
    const border = token("--border");
    return {
      layout: { background: { type: "solid", color: token("--panel") }, textColor: token("--muted"),
                fontFamily: token("--font-num") },
      grid: { vertLines: { color: border }, horzLines: { color: border } },
      rightPriceScale: { borderColor: border, minimumWidth: SCALE_WIDTH },
      timeScale: { borderColor: border },
    };
  }

  // Colors come from the CSS tokens so the charts follow light/dark mode.
  function applyColors() {
    if (!chart) return;
    const up = token("--up"), down = token("--down");
    chart.applyOptions(themeOptions());
    rsiChart.applyOptions({ ...themeOptions(), layout: { ...themeOptions().layout, attributionLogo: false } });
    candles.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down });
    MAS.forEach(([key, , color]) => maSeries[key].applyOptions({ color: token(color) }));
    rsiSeries.applyOptions({ color: token("--accent") });
    rsiGuides.forEach((l) => l.applyOptions({ color: token("--muted") }));
    setVolume(lastBars);
  }

  function setVolume(bars) {
    const up = token("--up"), down = token("--down");
    const hasVolume = bars.some((b) => b.volume > 0);  // FX pairs and some indices have none
    volume.setData(hasVolume ? bars.map((b) => ({
      time: b.time, value: b.volume, color: (b.close >= b.open ? up : down) + "55",
    })) : []);
    candles.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: hasVolume ? 0.25 : 0.08 } });
  }

  // Whitespace points ({time} only) keep every series the same length, so logical indexes match across charts.
  function lineData(bars, vals) {
    return bars.map((b, i) => (vals[i] === null ? { time: b.time } : { time: b.time, value: vals[i] }));
  }

  function lineOptions() {
    return { lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
  }

  function create(container, rsiContainer, hoverCallback) {
    onHover = hoverCallback;
    rsiBox = rsiContainer;
    chart = LightweightCharts.createChart(container, {
      autoSize: true,
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      timeScale: { rightOffset: 4 },
    });
    candles = chart.addCandlestickSeries({ borderVisible: false, priceLineVisible: true });
    volume = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "", lastValueVisible: false,
                                        priceLineVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    MAS.forEach(([key]) => { maSeries[key] = chart.addLineSeries(lineOptions()); });

    rsiChart = LightweightCharts.createChart(rsiContainer, {
      autoSize: true,
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      timeScale: { rightOffset: 4, visible: false },
      handleScroll: false,
      handleScale: false,
    });
    rsiSeries = rsiChart.addLineSeries({ ...lineOptions(), lastValueVisible: true, crosshairMarkerVisible: true,
                                         priceFormat: { type: "price", precision: 1, minMove: 0.1 },
                                         autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }) });
    rsiGuides = [30, 70].map((price) => rsiSeries.createPriceLine({ price, lineWidth: 1, lineStyle: 2, axisLabelVisible: false }));

    // The main chart drives the RSI chart; the RSI chart ignores scrolling and zooming itself.
    chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (range && enabled.rsi) rsiChart.timeScale().setVisibleLogicalRange(range);
    });

    chart.subscribeCrosshairMove((param) => {
      if (!onHover) return;
      const bar = param.time !== undefined ? param.seriesData.get(candles) : null;
      if (!bar) { onHover(null); return; }
      const vol = param.seriesData.get(volume);
      onHover({ ...bar, volume: vol ? vol.value : null, ...indicatorsAt(param.logical) });
    });
    applyColors();
  }

  // Values of the enabled indicators at bar index i (null when not enough history), for the legend.
  function indicatorsAt(i) {
    const out = {};
    Object.keys(values).forEach((key) => { if (enabled[key]) out[key] = values[key][i] ?? null; });
    return out;
  }

  function drawIndicators() {
    values = {};
    MAS.forEach(([key, n]) => {
      if (enabled[key]) values[key] = Indicators.sma(lastBars, n);
      maSeries[key].setData(enabled[key] ? lineData(lastBars, values[key]) : []);
    });
    rsiBox.hidden = !enabled.rsi;
    if (enabled.rsi) {
      values.rsi = Indicators.rsi(lastBars);
      rsiSeries.setData(lineData(lastBars, values.rsi));
      const range = chart.timeScale().getVisibleLogicalRange();
      if (range) rsiChart.timeScale().setVisibleLogicalRange(range);
    } else {
      rsiSeries.setData([]);
    }
  }

  // flags: {ma20, ma50, ma200, rsi} booleans.
  function setIndicators(flags) {
    enabled = { ...flags };
    if (chart) drawIndicators();
  }

  function setData(bars, { intraday = false, decimals = 2 } = {}) {
    lastBars = bars;
    const timeOpts = { timeScale: { timeVisible: intraday, secondsVisible: false } };
    chart.applyOptions(timeOpts);
    rsiChart.applyOptions(timeOpts);
    const priceFormat = { type: "price", precision: decimals, minMove: Math.pow(10, -decimals) };
    candles.applyOptions({ priceFormat });
    MAS.forEach(([key]) => maSeries[key].applyOptions({ priceFormat }));
    candles.setData(bars);
    setVolume(bars);
    chart.timeScale().fitContent();
    drawIndicators();
  }

  return { create, setData, setIndicators, applyColors };
})();
