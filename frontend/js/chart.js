// Price chart built on TradingView Lightweight Charts (`LightweightCharts` global). Exposed as `PriceChart`.
var PriceChart = (function () {
  let chart, candles, volume, onHover;
  let lastBars = [];

  function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  // Colors come from the CSS tokens so the chart follows light/dark mode.
  function applyColors() {
    if (!chart) return;
    const up = token("--up"), down = token("--down"), border = token("--border");
    chart.applyOptions({
      layout: { background: { type: "solid", color: token("--panel") }, textColor: token("--muted"),
                fontFamily: token("--font-num") },
      grid: { vertLines: { color: border }, horzLines: { color: border } },
      rightPriceScale: { borderColor: border },
      timeScale: { borderColor: border },
    });
    candles.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down });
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

  function create(container, hoverCallback) {
    onHover = hoverCallback;
    chart = LightweightCharts.createChart(container, {
      autoSize: true,
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      timeScale: { rightOffset: 4 },
    });
    candles = chart.addCandlestickSeries({ borderVisible: false, priceLineVisible: true });
    volume = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "", lastValueVisible: false,
                                        priceLineVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });

    chart.subscribeCrosshairMove((param) => {
      if (!onHover) return;
      const bar = param.time !== undefined ? param.seriesData.get(candles) : null;
      const vol = bar ? param.seriesData.get(volume) : null;
      onHover(bar ? { ...bar, volume: vol ? vol.value : null } : null);
    });
    applyColors();
  }

  function setData(bars, { intraday = false, decimals = 2 } = {}) {
    lastBars = bars;
    chart.applyOptions({ timeScale: { timeVisible: intraday, secondsVisible: false } });
    candles.applyOptions({ priceFormat: { type: "price", precision: decimals, minMove: Math.pow(10, -decimals) } });
    candles.setData(bars);
    setVolume(bars);
    chart.timeScale().fitContent();
  }

  return { create, setData, applyColors };
})();
