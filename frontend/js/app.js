// UI wiring: search, watchlist, chart ranges, side tabs, theme/fonts.
// Persisted settings live in localStorage under `bba.*` (e.g. bba.watchlist, bba.theme).
(function () {
  const RANGES = ["1D", "5D", "1M", "6M", "1Y", "5Y"];
  const REFRESH_MS = 60 * 1000;  // matches the backend quote cache
  const DEFAULT_WATCHLIST = [
    { symbol: "AAPL", name: "Apple Inc." },
    { symbol: "MSFT", name: "Microsoft Corporation" },
    { symbol: "NVDA", name: "NVIDIA Corporation" },
    { symbol: "EURUSD=X", name: "EUR/USD" },
    { symbol: "BTC-USD", name: "Bitcoin USD" },
  ];
  const FONT_STACKS = {
    text: { system: 'system-ui, -apple-system, "Segoe UI", sans-serif' },
    num: { system: 'ui-monospace, "Cascadia Mono", Consolas, monospace' },
  };

  const $ = (id) => document.getElementById(id);

  // ---- Storage (localStorage can be blocked; fall back to defaults) ----
  function load(key, fallback) {
    try {
      const raw = localStorage.getItem("bba." + key);
      return raw === null ? fallback : JSON.parse(raw);
    } catch (e) {
      return fallback;
    }
  }
  function save(key, value) {
    try { localStorage.setItem("bba." + key, JSON.stringify(value)); } catch (e) { /* ignore */ }
  }

  const state = {
    symbol: load("symbol", "AAPL"),
    range: load("range", "6M"),
    watchlist: load("watchlist", DEFAULT_WATCHLIST),
    quotes: {},  // symbol -> latest quote from /api/quotes or /api/quote
    pendingName: "",  // name from search/watchlist, shown until the quote arrives
  };

  // ---- Formatting ----
  function decimalsFor(symbol, price) {
    if (symbol.endsWith("=X")) return 4;
    if (price !== null && Math.abs(price) < 1) return 4;
    return 2;
  }
  function fmtPrice(value, symbol) {
    if (value === null || value === undefined) return "–";
    const d = decimalsFor(symbol, value);
    return value.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function fmtChange(q) {
    if (q.change === null || q.change === undefined) return "–";
    const sign = q.change > 0 ? "+" : "";
    const pct = q.change_pct === null ? "" : " (" + sign + q.change_pct.toFixed(2) + "%)";
    return sign + fmtPrice(q.change, q.symbol) + pct;
  }
  function fmtPct(q) {
    if (q.change_pct === null || q.change_pct === undefined) return "–";
    return (q.change_pct > 0 ? "+" : "") + q.change_pct.toFixed(2) + "%";
  }
  function fmtCompact(value) {
    if (!value) return "–";
    return value.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 2 });
  }
  function dirClass(change) {
    return change > 0 ? "up" : change < 0 ? "down" : "";
  }
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // ---- Theme and fonts ----
  const THEMES = ["auto", "light", "dark"];
  const media = window.matchMedia("(prefers-color-scheme: dark)");

  function applyTheme(theme) {
    if (theme === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", theme);
    $("theme").textContent = theme[0].toUpperCase() + theme.slice(1);
    PriceChart.applyColors();
  }
  $("theme").addEventListener("click", () => {
    const next = THEMES[(THEMES.indexOf(load("theme", "auto")) + 1) % THEMES.length];
    save("theme", next);
    applyTheme(next);
  });
  media.addEventListener("change", () => PriceChart.applyColors());

  function applyFont(kind, value) {
    const stack = FONT_STACKS[kind][value] || '"' + value + '", ' + FONT_STACKS[kind].system;
    document.documentElement.style.setProperty(kind === "text" ? "--font-text" : "--font-num", stack);
    $(kind === "text" ? "font-text" : "font-num").value = value;
    PriceChart.applyColors();
  }
  [["text", "font-text", "Inter"], ["num", "font-num", "JetBrains Mono"]].forEach(([kind, id, fallback]) => {
    $(id).addEventListener("change", (e) => {
      save("font." + kind, e.target.value);
      applyFont(kind, e.target.value);
    });
    applyFont(kind, load("font." + kind, fallback));
  });

  // ---- Search ----
  const searchInput = $("search");
  const resultsList = $("search-results");
  let searchTimer, searchSeq = 0, results = [], activeIndex = -1;

  function closeResults() {
    resultsList.hidden = true;
    searchInput.setAttribute("aria-expanded", "false");
    activeIndex = -1;
  }
  function renderResults() {
    resultsList.replaceChildren();
    results.forEach((r, i) => {
      const li = el("li");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(i === activeIndex));
      li.append(el("span", "sym num", r.symbol), el("span", "name", r.name),
                el("span", "meta", [r.exchange, r.type].filter(Boolean).join(" · ")));
      li.addEventListener("mousedown", (e) => {
        e.preventDefault();  // keep focus so blur doesn't close the list first
        pickResult(r);
      });
      resultsList.append(li);
    });
    resultsList.hidden = results.length === 0;
    searchInput.setAttribute("aria-expanded", String(results.length > 0));
  }
  function pickResult(r) {
    searchInput.value = "";
    closeResults();
    selectSymbol(r.symbol, r.name);
  }

  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    const q = searchInput.value.trim();
    if (!q) { results = []; closeResults(); return; }
    searchTimer = setTimeout(async () => {
      const seq = ++searchSeq;
      try {
        const found = await Api.search(q);
        if (seq !== searchSeq) return;  // a newer search already started
        results = found;
        activeIndex = found.length ? 0 : -1;
        renderResults();
      } catch (e) {
        if (seq === searchSeq) { results = []; closeResults(); }
      }
    }, 250);
  });
  searchInput.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!results.length) return;
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : -1;
      activeIndex = (activeIndex + step + results.length) % results.length;
      renderResults();
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (!resultsList.hidden && results[activeIndex]) pickResult(results[activeIndex]);
      else if (searchInput.value.trim()) pickResult({ symbol: searchInput.value.trim().toUpperCase(), name: "" });
    } else if (e.key === "Escape") {
      closeResults();
    }
  });
  searchInput.addEventListener("blur", closeResults);

  // ---- Watchlist ----
  function inWatchlist(symbol) {
    return state.watchlist.some((w) => w.symbol === symbol);
  }
  function toggleWatchlist(symbol, name) {
    if (inWatchlist(symbol)) state.watchlist = state.watchlist.filter((w) => w.symbol !== symbol);
    else state.watchlist.push({ symbol, name: name || "" });
    save("watchlist", state.watchlist);
    renderWatchlist();
    renderQuoteHeader();
    refreshWatchlist();
  }
  function renderWatchlist() {
    const list = $("watchlist-items");
    list.replaceChildren();
    $("watchlist-empty").hidden = state.watchlist.length > 0;
    state.watchlist.forEach((w) => {
      const q = state.quotes[w.symbol];
      const li = el("li", w.symbol === state.symbol ? "active" : "");
      li.tabIndex = 0;
      const remove = el("button", "remove", "×");
      remove.title = "Remove " + w.symbol;
      remove.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleWatchlist(w.symbol);
      });
      li.append(
        el("span", "sym", w.symbol),
        el("span", "price num", q ? fmtPrice(q.price, w.symbol) : "–"),
        el("span", "name", w.name || ""),
        el("span", "chg num " + (q ? dirClass(q.change) : ""), q ? fmtPct(q) : ""),
        remove,
      );
      li.addEventListener("click", () => selectSymbol(w.symbol, w.name));
      li.addEventListener("keydown", (e) => { if (e.key === "Enter") selectSymbol(w.symbol, w.name); });
      list.append(li);
    });
  }
  async function refreshWatchlist() {
    if (!state.watchlist.length) return;
    try {
      const quotes = await Api.quotes(state.watchlist.map((w) => w.symbol));
      quotes.forEach((q) => { state.quotes[q.symbol] = { ...state.quotes[q.symbol], ...q }; });
      renderWatchlist();
    } catch (e) {
      console.warn("Watchlist refresh failed:", e);
    }
  }

  // ---- Snapshot strip ----
  async function refreshSnapshot() {
    try {
      const items = await Api.snapshot();
      const strip = $("snapshot");
      strip.replaceChildren();
      items.forEach((q) => {
        const btn = el("button", "snap");
        btn.title = q.symbol;
        const val = el("span", "val num");
        val.append(fmtPrice(q.price, q.symbol) + " ", el("span", dirClass(q.change), fmtPct(q)));
        btn.append(el("span", "label", q.name), val);
        btn.addEventListener("click", () => selectSymbol(q.symbol, q.name));
        strip.append(btn);
      });
    } catch (e) {
      console.warn("Snapshot failed:", e);
    }
  }

  // ---- Quote header ----
  let quoteError = null;

  function renderQuoteHeader() {
    const header = $("quote-header");
    header.replaceChildren();
    const q = state.quotes[state.symbol];
    const title = el("div", "quote-title");
    const watched = state.watchlist.find((w) => w.symbol === state.symbol);
    title.append(el("div", "sym", state.symbol), el("div", "name", (q && q.name) || (watched && watched.name) || state.pendingName || ""));
    header.append(title);

    if (quoteError) {
      header.append(el("div", "quote-error", quoteError));
    } else if (q) {
      const price = el("div", "quote-price num");
      price.append(el("span", "price", fmtPrice(q.price, q.symbol)), el("span", dirClass(q.change), fmtChange(q)));
      const stats = el("div", "quote-stats");
      const stat = (label, value) => {
        const s = el("div", "", label);
        s.append(el("b", "num", value));
        return s;
      };
      stats.append(stat("Volume", fmtCompact(q.volume)));
      if (q.market_cap) stats.append(stat("Mkt cap", fmtCompact(q.market_cap)));
      if (q.currency) stats.append(stat("Currency", q.currency));
      if (q.exchange) stats.append(stat("Exchange", q.exchange));
      if (q.as_of) stats.append(stat("As of", q.as_of));
      header.append(price, stats);
    }

    const btn = el("button", "btn", inWatchlist(state.symbol) ? "− Watchlist" : "+ Watchlist");
    btn.addEventListener("click", () => toggleWatchlist(state.symbol, q && q.name));
    header.append(btn);
  }

  async function refreshQuote() {
    const symbol = state.symbol;
    try {
      const q = await Api.quote(symbol);
      if (symbol !== state.symbol) return;
      state.quotes[symbol] = q;
      quoteError = null;
      // Fill in a missing watchlist name now that we know it.
      const w = state.watchlist.find((x) => x.symbol === symbol);
      if (w && !w.name && q.name) { w.name = q.name; save("watchlist", state.watchlist); renderWatchlist(); }
    } catch (e) {
      if (symbol !== state.symbol) return;
      quoteError = e.status === 404 ? "No data for " + symbol : "Quote unavailable right now";
    }
    renderQuoteHeader();
  }

  // ---- Chart ----
  let historySeq = 0;

  function showChartMessage(text) {
    const msg = $("chart-msg");
    msg.textContent = text || "";
    msg.hidden = !text;
  }

  async function loadHistory() {
    const seq = ++historySeq;
    const { symbol, range } = state;
    showChartMessage("Loading…");
    try {
      const bars = await Api.history(symbol, range);
      if (seq !== historySeq) return;
      const last = bars.length ? bars[bars.length - 1].close : null;
      PriceChart.setData(bars, { intraday: range === "1D" || range === "5D", decimals: decimalsFor(symbol, last) });
      showChartMessage(bars.length ? "" : "No data for this range");
    } catch (e) {
      if (seq !== historySeq) return;
      PriceChart.setData([]);
      showChartMessage(e.status === 404 ? "No chart data for " + symbol : "Chart data unavailable right now");
    }
  }

  function renderRanges() {
    const box = $("ranges");
    box.replaceChildren();
    RANGES.forEach((r) => {
      const btn = el("button", r === state.range ? "active" : "", r);
      btn.setAttribute("aria-pressed", String(r === state.range));
      btn.addEventListener("click", () => {
        if (r === state.range) return;
        state.range = r;
        save("range", r);
        renderRanges();
        loadHistory();
      });
      box.append(btn);
    });
  }

  function renderLegend(bar) {
    const legend = $("legend");
    if (!bar) { legend.textContent = ""; return; }
    const p = (v) => fmtPrice(v, state.symbol);
    const parts = ["O " + p(bar.open), "H " + p(bar.high), "L " + p(bar.low), "C " + p(bar.close)];
    if (bar.volume) parts.push("V " + fmtCompact(bar.volume));
    legend.textContent = parts.join("  ");
  }

  // ---- Selection ----
  function selectSymbol(symbol, name) {
    symbol = symbol.toUpperCase();
    state.symbol = symbol;
    save("symbol", symbol);
    state.pendingName = name || "";
    quoteError = null;
    renderQuoteHeader();
    renderWatchlist();
    refreshQuote();
    loadHistory();
  }

  // ---- Side tabs (content arrives in Phases 2-4) ----
  const TAB_PHASE = { news: 2, calendar: 2, macro: 2, fundamentals: 3, research: 4 };
  document.querySelectorAll(".tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b === btn));
      showTab(btn.dataset.tab);
    });
  });
  function showTab(tab) {
    $("tab-body").replaceChildren(el("p", "muted", "Coming in Phase " + TAB_PHASE[tab] + "."));
  }

  // ---- Start ----
  PriceChart.create($("chart"), renderLegend);
  applyTheme(load("theme", "auto"));
  if (!RANGES.includes(state.range)) state.range = "6M";
  renderRanges();
  renderWatchlist();
  showTab("news");
  selectSymbol(state.symbol);
  refreshWatchlist();
  refreshSnapshot();

  setInterval(() => {
    if (document.hidden) return;
    refreshWatchlist();
    refreshSnapshot();
    refreshQuote();
  }, REFRESH_MS);
})();
