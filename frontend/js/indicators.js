// Technical indicators computed from OHLCV bars. Exposed as `Indicators`.
// Each function returns an array the same length as `bars`, with null where there isn't enough history yet.
var Indicators = (function () {
  // Simple moving average of the close over n bars.
  function sma(bars, n) {
    const out = new Array(bars.length).fill(null);
    let sum = 0;
    for (let i = 0; i < bars.length; i++) {
      sum += bars[i].close;
      if (i >= n) sum -= bars[i - n].close;
      if (i >= n - 1) out[i] = sum / n;
    }
    return out;
  }

  // Relative Strength Index with Wilder's smoothing (the standard 14-period RSI).
  function rsi(bars, n = 14) {
    const out = new Array(bars.length).fill(null);
    if (bars.length <= n) return out;
    let gain = 0, loss = 0;
    for (let i = 1; i <= n; i++) {
      const d = bars[i].close - bars[i - 1].close;
      if (d > 0) gain += d; else loss -= d;
    }
    gain /= n;
    loss /= n;
    const value = () => (loss === 0 ? 100 : 100 - 100 / (1 + gain / loss));
    out[n] = value();
    for (let i = n + 1; i < bars.length; i++) {
      const d = bars[i].close - bars[i - 1].close;
      gain = (gain * (n - 1) + Math.max(d, 0)) / n;
      loss = (loss * (n - 1) + Math.max(-d, 0)) / n;
      out[i] = value();
    }
    return out;
  }

  return { sma, rsi };
})();
