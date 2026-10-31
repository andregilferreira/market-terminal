// UI wiring: search, watchlist, chart ranges, side tabs, theme.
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

  // Several named watchlists: bba.watchlists = {active, lists: {name: [{symbol, name}]}}. The first run moves the
  // old single list (bba.watchlist) into "Default". state.watchlist is always the active list.
  function loadWatchlists() {
    const stored = load("watchlists", null);
    if (stored && stored.lists && Object.keys(stored.lists).length) {
      if (!stored.lists[stored.active]) stored.active = Object.keys(stored.lists)[0];
      return stored;
    }
    return { active: "Default", lists: { Default: load("watchlist", DEFAULT_WATCHLIST) } };
  }
  const watchlists = loadWatchlists();

  const state = {
    symbol: load("symbol", "AAPL"),
    range: load("range", "6M"),
    watchlist: watchlists.lists[watchlists.active],
    metrics: {},  // symbol -> screener row (P/E, market cap...), US stocks over $2B only
    columns: load("watchlist.columns", []),  // extra figures shown under each watchlist row
    quotes: {},  // symbol -> latest quote from /api/quotes or /api/quote
    pendingName: "",  // name from search/watchlist, shown until the quote arrives
    indicators: load("indicators", {}),  // {ma20, ma50, ma200, rsi} toggles
    portfolio: load("portfolio", []),  // [{symbol, shares, cost}], cost = average price paid per share
    leftView: load("leftView", "watchlist"),  // watchlist | portfolio | heatmap
    alerts: load("alerts", []),  // [{id, symbol, op: "above"|"below", price, triggered: null | {at, price}}]
    compare: load("compare", []),  // [{symbol, slot}] drawn as % change against the chart's symbol; slot 0–3 keeps its color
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

  // ---- Theme ----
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

  // ---- Full-screen pages (live map, screener...): each replaces the markets layout while open ----
  function boardPage(view, board) {
    return { view, open: () => board.open($(view), (s, name) => selectSymbol(s, name)), close: () => board.close() };
  }
  const PAGES = {
    map: { view: "map-view", open: (arg) => LiveMap.open($("map"), $("map-layers"), $("map-status"), arg),
           close: () => LiveMap.close() },
    screener: { view: "screener-view", open: () => Screener.open($("screener-view"), (s, name) => selectSymbol(s, name)) },
    analytics: { view: "analytics-view",
                 open: () => Analytics.open($("analytics-view"), state.portfolio, pfBase,
                                            (s) => selectSymbol(s)) },
    dash: boardPage("dash-view", Dashboard.create("dash", "Market dashboard", "Today's move and the last month")),
    fx: boardPage("fx-view", Dashboard.create("fx", "Currencies", "Major, cross and emerging-market rates")),
    crypto: boardPage("crypto-view", Dashboard.create("crypto", "Crypto", "Coins in US dollars, plus related funds and stocks")),
  };
  let page = null;  // null = the markets layout
  function setPage(name, arg) {
    if (name === page && !arg) return;
    if (page && page !== name && PAGES[page].close) PAGES[page].close();
    page = name;
    document.querySelector(".layout").hidden = !!name;
    Object.entries(PAGES).forEach(([key, p]) => { $(p.view).hidden = key !== name; });
    $("map-btn").textContent = name ? "Markets" : "Map";
    $("map-btn").setAttribute("aria-pressed", String(!!name));
    if (name) PAGES[name].open(arg);
  }
  function setMapOpen(open, layer) {
    setPage(open ? "map" : null, layer);
  }
  $("map-btn").addEventListener("click", () => setPage(page ? null : "map"));

  // ---- Guide: a dialog for new users, offered once on the first visit (bba.guideSeen) ----
  const guide = $("guide");
  function openGuide() {
    save("guideSeen", true);
    if (!guide.open) guide.showModal();
    guide.querySelector(".guide-body").scrollTop = 0;
  }
  $("guide-btn").addEventListener("click", openGuide);
  guide.querySelector("[data-close]").addEventListener("click", () => guide.close());
  guide.addEventListener("click", (e) => { if (e.target === guide) guide.close(); });  // the backdrop
  function offerGuide() {
    if (load("guideSeen", false)) return;
    save("guideSeen", true);
    const open = el("button", "btn", "Open the guide");
    open.addEventListener("click", () => { open.closest(".toast").remove(); openGuide(); });
    const offer = showToast("New here? A short guide explains each panel, the commands and where the data comes from.");
    offer.append(el("div", "toast-actions"));
    offer.lastChild.append(open);
  }

  // ---- Search ----
  const searchInput = $("search");
  const resultsList = $("search-results");
  let searchTimer, searchSeq = 0, results = [], activeIndex = -1;

  function closeResults() {
    // Cancel a search still waiting or in flight, or its results reopen the list after Enter ran a command.
    clearTimeout(searchTimer);
    ++searchSeq;
    resultsList.hidden = true;
    searchInput.setAttribute("aria-expanded", "false");
    activeIndex = -1;
  }
  function renderResults() {
    resultsList.replaceChildren();
    results.forEach((r, i) => {
      const li = el("li", r.command ? "cmd" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(i === activeIndex));
      if (r.command) li.append(el("span", "sym num", commandText(r.command)), el("span", "name", "→ " + commandLabel(r.command)),
                               el("span", "meta", "Command"));
      else li.append(el("span", "sym num", r.symbol), el("span", "name", r.name),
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
    if (r.command) runCommand(r.command);
    else selectSymbol(r.symbol, r.name);
  }

  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    const q = searchInput.value.trim();
    if (!q) { results = []; closeResults(); return; }
    // A command shows as the first row right away; a bare code ("FA") could also be a ticker, so still search.
    const command = parseCommand(q);
    const hint = command ? [{ command }] : [];
    const multiWord = /\s/.test(q);
    if (command || results.some((r) => r.command)) {
      results = multiWord ? hint : hint.concat(results.filter((r) => !r.command));
      activeIndex = results.length ? 0 : -1;
      renderResults();
    }
    if (command && multiWord) { ++searchSeq; return; }
    searchTimer = setTimeout(async () => {
      const seq = ++searchSeq;
      try {
        const found = await Api.search(q);
        if (seq !== searchSeq) return;  // a newer search already started
        results = hint.concat(found);
        activeIndex = results.length ? 0 : -1;
        renderResults();
      } catch (e) {
        if (seq === searchSeq) { results = hint; activeIndex = hint.length ? 0 : -1; renderResults(); }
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
      const q = searchInput.value.trim();
      const command = q && parseCommand(q);
      if (!resultsList.hidden && results[activeIndex]) pickResult(results[activeIndex]);
      else if (command) pickResult({ command });
      else if (q) pickResult({ symbol: q.toUpperCase(), name: "" });
    } else if (e.key === "Escape") {
      closeResults();
    }
  });
  searchInput.addEventListener("blur", closeResults);

  // ---- Command bar: "AAPL FA", "NVDA GP 1Y", "CAL", "?" ----
  // Codes follow Bloomberg's mnemonics. Codes with `symbol: true` act on a ticker, or on the current one when
  // typed alone. `args` lists the allowed optional argument.
  const COMMANDS = {
    GP: { label: "Chart", symbol: true, args: RANGES, run: (s, arg) => openChart(s, arg) },
    N: { label: "News", symbol: true, run: (s) => { save("news.mode", "ticker"); openTab("news", s); } },
    FA: { label: "Financials", symbol: true, run: (s) => openCompany("financials", s) },
    ERN: { label: "Earnings", symbol: true, run: (s) => openCompany("earnings", s) },
    DVD: { label: "Dividends", symbol: true, run: (s) => openCompany("earnings", s, "dividends") },
    ANR: { label: "Analyst ratings", symbol: true, run: (s) => openCompany("earnings", s, "analysts") },
    ALRT: { label: "Price alert", symbol: true, run: (s) => { if (s !== state.symbol) selectSymbol(s); openAlertForm(); } },
    COMP: { label: "Compare on chart", symbol: true, run: (s) => (s === state.symbol ? openCompare() : addCompare(s)) },
    INS: { label: "Insider trades", symbol: true, run: (s) => openCompany("ownership", s, "insiders") },
    HDS: { label: "Big investors", symbol: true, run: (s) => openCompany("ownership", s, "holders") },
    OMON: { label: "Options chain", symbol: true, run: (s) => openCompany("options", s) },
    DES: { label: "Company overview", symbol: true, run: (s) => openCompany("overview", s) },
    CAL: { label: "Economic calendar", run: () => showTab("calendar") },
    ECO: { label: "Macro", run: () => showTab("macro") },
    PORT: { label: "Portfolio", run: () => setLeftView("portfolio") },
    RISK: { label: "Portfolio analytics", page: true, run: () => setPage("analytics") },
    HEAT: { label: "Heatmap", run: () => setLeftView("heatmap") },
    DASH: { label: "Market dashboard", page: true, run: () => setPage("dash") },
    FX: { label: "Currencies and cross rates", page: true, run: () => setPage("fx") },
    CRYPTO: { label: "Crypto", page: true, run: () => setPage("crypto") },
    SCRN: { label: "Stock screener", page: true, run: () => setPage("screener") },
    MAP: { label: "Live map", page: true, run: () => setMapOpen(true) },
    FLT: { label: "Live flights", page: true, run: () => setMapOpen(true, "flights") },
    SHIP: { label: "Live ships", page: true, run: () => setMapOpen(true, "ships") },
    TRN: { label: "Live trains", page: true, run: () => setMapOpen(true, "trains") },
    GUIDE: { label: "Guide for new users", overlay: true, run: () => openGuide() },
    HELP: { label: "List commands", run: () => showHelp() },
  };
  COMMANDS["?"] = COMMANDS.HELP;

  // Returns {code, symbol, arg} or null. "AAPL CAL" and unknown arguments are not commands.
  function parseCommand(text) {
    const parts = text.trim().toUpperCase().split(/\s+/);
    const bare = COMMANDS[parts[0]] !== undefined;
    const [symbol, code, arg] = bare ? [null, ...parts] : parts;
    const cmd = COMMANDS[code];
    if (!cmd || parts.length > (bare ? 2 : 3)) return null;
    if (symbol && !cmd.symbol) return null;
    if (arg !== undefined && !(cmd.args || []).includes(arg)) return null;
    return { code, symbol: cmd.symbol ? symbol || state.symbol : null, arg };
  }
  function commandText(c) {
    return [c.symbol, c.code, c.arg].filter(Boolean).join(" ");
  }
  function commandLabel(c) {
    return COMMANDS[c.code].label + (c.arg ? " (" + c.arg + ")" : "");
  }
  function runCommand(c) {
    if (!COMMANDS[c.code].page && !COMMANDS[c.code].overlay) setPage(null);
    COMMANDS[c.code].run(c.symbol, c.arg);
  }
  function openTab(tab, symbol) {
    if (symbol !== state.symbol) selectSymbol(symbol);
    showTab(tab);
  }
  function openCompany(view, symbol, sectionId) {
    save("company.view", view);
    pendingSection = sectionId || null;
    openTab("company", symbol);
  }
  function openChart(symbol, range) {
    if (symbol === state.symbol) { if (range) setRange(range); return; }
    if (range) { state.range = range; save("range", range); renderRanges(); }
    selectSymbol(symbol);
  }

  // Lists the commands in the side panel until a tab is clicked.
  function showHelp() {
    ++tabSeq;
    const body = $("tab-body");
    body.scrollTop = 0;
    const list = el("ul", "filings");
    Object.entries(COMMANDS).forEach(([code, cmd]) => {
      if (code === "?") return;
      const example = code === "GP" ? "NVDA GP 1Y" : code === "COMP" ? "MSFT COMP" : cmd.symbol ? "AAPL " + code : code;
      const li = el("li");
      li.append(el("span", "form num", code), el("span", "", cmd.label + (code === "HELP" ? " (or ?)" : "")),
                el("span", "filing-date num", example));
      list.append(li);
    });
    body.replaceChildren(el("h3", "fund-section", "Commands"), list,
      el("p", "source-note", "Type a ticker plus a code and press Enter. A code on its own acts on the current symbol " +
                             "(COMP adds the ticker to the chart's comparison; on its own it opens the compare bar). " +
                             "Chart ranges: " + RANGES.join(", ") + "."));
  }

  // ---- Watchlist ----
  function inWatchlist(symbol) {
    return state.watchlist.some((w) => w.symbol === symbol);
  }
  function toggleWatchlist(symbol, name) {
    if (inWatchlist(symbol)) state.watchlist = state.watchlist.filter((w) => w.symbol !== symbol);
    else state.watchlist.push({ symbol, name: name || "" });
    saveWatchlists();
    renderWatchlist();
    renderQuoteHeader();
    refreshQuotes();
  }
  function saveWatchlists() {
    watchlists.lists[watchlists.active] = state.watchlist;
    save("watchlists", watchlists);
  }

  // Extra figures a watchlist row can show under the name (from /api/metrics).
  const fixed = (v, d) => (v === null || v === undefined ? "–" : v.toFixed(d));
  const COLUMNS = [
    ["market_cap", "Mkt cap", (m) => fmtCompact(m.market_cap)],
    ["pe", "P/E", (m) => fixed(m.pe, 1)],
    ["forward_pe", "Fwd P/E", (m) => fixed(m.forward_pe, 1)],
    ["div_yield", "Yield", (m) => (m.div_yield === null ? "–" : m.div_yield.toFixed(2) + "%")],
    ["change_52w_pct", "1Y", (m) => (m.change_52w_pct === null ? "–"
      : (m.change_52w_pct > 0 ? "+" : "") + m.change_52w_pct.toFixed(1) + "%")],
    ["avg_volume", "Avg vol", (m) => fmtCompact(m.avg_volume)],
    ["rating", "Rating", (m) => fixed(m.rating, 1)],
    ["range_52w", "52w range", null],
  ];
  let watchlistEdit = null;  // null | "new" | "rename" | "delete" | "columns"

  function switchWatchlist(name) {
    saveWatchlists();
    watchlists.active = name;
    state.watchlist = watchlists.lists[name];
    save("watchlists", watchlists);
    renderWatchlist();
    refreshQuotes();
  }

  function chipButton(text, title, onClick, active) {
    const b = el("button", "chip" + (active ? " active" : ""), text);
    b.type = "button";
    b.title = title;
    b.addEventListener("click", onClick);
    return b;
  }

  function watchlistNameForm() {
    const renaming = watchlistEdit === "rename";
    const form = el("form", "wl-form");
    const input = el("input");
    Object.assign(input, { maxLength: 24, placeholder: "Watchlist name", value: renaming ? watchlists.active : "" });
    input.setAttribute("aria-label", "Watchlist name");
    form.append(input, el("button", "btn", renaming ? "Rename" : "Create"));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const name = input.value.trim();
      if (!name || (watchlists.lists[name] && name !== watchlists.active)) { input.focus(); return; }
      watchlistEdit = null;
      if (!renaming) {
        saveWatchlists();
        watchlists.lists[name] = [];
        switchWatchlist(name);
        return;
      }
      const renamed = {};
      Object.entries(watchlists.lists).forEach(([k, v]) => { renamed[k === watchlists.active ? name : k] = v; });
      watchlists.lists = renamed;
      watchlists.active = name;
      save("watchlists", watchlists);
      renderWatchlist();
    });
    setTimeout(() => input.focus(), 0);
    return form;
  }

  function renderWatchlistBar() {
    const bar = $("watchlist-bar");
    const pick = el("select");
    pick.setAttribute("aria-label", "Watchlist");
    Object.keys(watchlists.lists).forEach((name) => {
      const o = el("option", "", name + " (" + watchlists.lists[name].length + ")");
      o.value = name;
      o.selected = name === watchlists.active;
      pick.append(o);
    });
    pick.addEventListener("change", () => { watchlistEdit = null; switchWatchlist(pick.value); });
    const toggle = (mode) => () => { watchlistEdit = watchlistEdit === mode ? null : mode; renderWatchlistBar(); };
    const row = el("div", "wl-row");
    row.append(pick,
               chipButton("New", "Create a watchlist", toggle("new"), watchlistEdit === "new"),
               chipButton("Rename", "Rename this watchlist", toggle("rename"), watchlistEdit === "rename"),
               chipButton("Columns", "Choose figures shown under each symbol", toggle("columns"), watchlistEdit === "columns"));
    if (Object.keys(watchlists.lists).length > 1) {
      row.append(chipButton("Delete", "Delete this watchlist", toggle("delete"), watchlistEdit === "delete"));
    }
    const parts = [row];
    if (watchlistEdit === "new" || watchlistEdit === "rename") {
      parts.push(watchlistNameForm());
    } else if (watchlistEdit === "delete") {
      const box = el("div", "wl-form");
      box.append(el("span", "", "Delete “" + watchlists.active + "”?"),
                 chipButton("Delete", "Delete it", () => {
                   delete watchlists.lists[watchlists.active];
                   watchlistEdit = null;
                   watchlists.active = Object.keys(watchlists.lists)[0];
                   state.watchlist = watchlists.lists[watchlists.active];
                   save("watchlists", watchlists);
                   renderWatchlist();
                   refreshQuotes();
                 }),
                 chipButton("Keep", "Cancel", () => { watchlistEdit = null; renderWatchlistBar(); }));
      parts.push(box);
    } else if (watchlistEdit === "columns") {
      const chips = el("div", "chips wl-columns");
      COLUMNS.forEach(([key, label]) => {
        chips.append(chipButton(label, "Show " + label, () => {
          state.columns = state.columns.includes(key) ? state.columns.filter((c) => c !== key) : [...state.columns, key];
          save("watchlist.columns", state.columns);
          renderWatchlist();
        }, state.columns.includes(key)));
      });
      parts.push(chips, el("p", "pf-note", "Figures cover US stocks over $2B, from the screener's hourly data."));
    }
    bar.replaceChildren(...parts);
  }

  // A thin bar: where today's price sits between the 52-week low and high.
  function rangeBar(m, price) {
    const box = el("span", "wl-range");
    if (!m.low_52w || !m.high_52w || m.high_52w <= m.low_52w) return box;
    const pos = Math.max(0, Math.min(1, ((price ?? m.price) - m.low_52w) / (m.high_52w - m.low_52w)));
    const track = el("span", "wl-range-track");
    const dot = el("span", "wl-range-dot");
    dot.style.left = (pos * 100).toFixed(1) + "%";
    track.append(dot);
    box.title = "52-week range " + m.low_52w.toFixed(2) + " – " + m.high_52w.toFixed(2);
    box.append(el("span", "", m.low_52w.toFixed(0)), track, el("span", "", m.high_52w.toFixed(0)));
    return box;
  }

  function metricsLine(w, q) {
    const m = state.metrics[w.symbol];
    if (!state.columns.length || !m) return null;
    const line = el("span", "wl-metrics num");
    COLUMNS.forEach(([key, label, fmt]) => {
      if (!state.columns.includes(key)) return;
      line.append(key === "range_52w" ? rangeBar(m, q && q.price) : el("span", "", label + " " + fmt(m)));
    });
    return line;
  }

  // Fetched once per set of symbols (the server's copy only changes hourly).
  let metricsFor = "";
  async function refreshMetrics() {
    const symbols = state.watchlist.map((w) => w.symbol).filter((s) => /^[A-Z][A-Z.]*$/.test(s));
    const key = symbols.join(",");
    if (!state.columns.length || !symbols.length || key === metricsFor) return;
    metricsFor = key;
    try {
      Object.assign(state.metrics, await Api.metrics(symbols));
      renderWatchlist();
    } catch (e) {
      metricsFor = "";
      console.warn("Watchlist figures failed:", e);
    }
  }

  function renderWatchlist() {
    // Quote refreshes redraw the list every minute; leave a half-typed name alone.
    if (watchlistEdit !== "new" && watchlistEdit !== "rename") renderWatchlistBar();
    refreshMetrics();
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
      const extra = metricsLine(w, q);
      if (extra) li.append(extra);
      li.addEventListener("click", () => selectSymbol(w.symbol, w.name));
      li.addEventListener("keydown", (e) => { if (e.key === "Enter") selectSymbol(w.symbol, w.name); });
      list.append(li);
    });
    renderAlerts();
    renderHeatmap();
  }
  // One batched request for every symbol the left panel shows.
  async function refreshQuotes() {
    const symbols = [...new Set([...state.watchlist, ...state.portfolio, ...activeAlerts()].map((x) => x.symbol))];
    if (!symbols.length) return;
    try {
      const quotes = await Api.quotes(symbols);
      quotes.forEach((q) => { state.quotes[q.symbol] = { ...state.quotes[q.symbol], ...q }; });
      checkAlerts();
      renderWatchlist();
      renderPortfolio();
    } catch (e) {
      console.warn("Quote refresh failed:", e);
    }
  }

  // ---- Price alerts: checked on every quote refresh while the app is open ----
  let alertFormOpen = false;
  const activeAlerts = () => state.alerts.filter((a) => !a.triggered);

  function saveAlerts() {
    save("alerts", state.alerts);
    renderAlerts();
    renderQuoteHeader();
  }
  function addAlert(symbol, op, price) {
    state.alerts.push({ id: Date.now(), symbol, op, price, triggered: null });
    alertFormOpen = false;
    saveAlerts();
    // Asked on the click that creates an alert, since browsers only allow the prompt after a user action.
    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
    checkAlerts();
  }
  function removeAlert(id) {
    state.alerts = state.alerts.filter((a) => a.id !== id);
    saveAlerts();
  }

  function checkAlerts() {
    let fired = false;
    activeAlerts().forEach((a) => {
      const q = state.quotes[a.symbol];
      if (!q || q.price === null || q.price === undefined) return;
      if (a.op === "above" ? q.price >= a.price : q.price <= a.price) {
        a.triggered = { at: new Date().toISOString(), price: q.price };
        notify(a);
        fired = true;
      }
    });
    if (fired) saveAlerts();
  }

  function notify(a) {
    const title = a.symbol + " is " + a.op + " " + fmtPrice(a.price, a.symbol);
    const body = "Now " + fmtPrice(a.triggered.price, a.symbol);
    if ("Notification" in window && Notification.permission === "granted") {
      try {
        const n = new Notification(title, { body, tag: "bba-" + a.id });
        n.onclick = () => { window.focus(); selectSymbol(a.symbol); n.close(); };
      } catch (e) { /* some browsers only allow notifications from a service worker */ }
    }
    showToast(title + " · now " + fmtPrice(a.triggered.price, a.symbol));
  }
  function showToast(text) {
    const box = $("toasts");
    const toast = el("div", "toast", text);
    const close = el("button", "toast-close", "\u00d7");
    close.title = "Dismiss";
    close.addEventListener("click", () => toast.remove());
    toast.append(close);
    box.append(toast);
    setTimeout(() => toast.remove(), 15000);
    return toast;
  }

  function renderAlerts() {
    const box = $("alerts");
    box.replaceChildren();
    if (!state.alerts.length) return;
    box.append(el("h2", "", "Alerts"));
    const list = el("ul", "watchlist alert-list");
    // Active first, then triggered (newest first).
    const sorted = [...activeAlerts(), ...state.alerts.filter((a) => a.triggered).reverse()];
    sorted.forEach((a) => {
      const li = el("li", a.triggered ? "triggered" : "");
      li.tabIndex = 0;
      const q = state.quotes[a.symbol];
      const status = a.triggered
        ? "Hit " + new Date(a.triggered.at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
        : q && q.price !== null && q.price !== undefined ? "Now " + fmtPrice(q.price, a.symbol) : "Waiting";
      const remove = el("button", "remove", "\u00d7");
      remove.title = a.triggered ? "Clear" : "Delete alert";
      remove.addEventListener("click", (e) => { e.stopPropagation(); removeAlert(a.id); });
      li.append(el("span", "sym", a.symbol), el("span", "price num", (a.op === "above" ? "≥ " : "≤ ") + fmtPrice(a.price, a.symbol)),
                el("span", "name", a.triggered ? "Triggered" : "Active"), el("span", "chg num", status), remove);
      li.addEventListener("click", () => selectSymbol(a.symbol));
      li.addEventListener("keydown", (e) => { if (e.key === "Enter") selectSymbol(a.symbol); });
      list.append(li);
    });
    box.append(list, el("p", "pf-note", "Alerts are checked every minute while this page is open, even in a background tab."));
  }

  function openAlertForm() {
    alertFormOpen = true;
    renderQuoteHeader();
    const input = $("quote-header").querySelector(".alert-form input");
    if (input) input.focus();
  }

  // "Alert when AAPL goes [above] [350.00] Set": the direction follows the typed price until it's picked by hand.
  function alertForm(q) {
    const form = el("form", "alert-form holding-form");
    const current = q && q.price !== null && q.price !== undefined ? q.price : null;
    const op = el("select");
    [["above", "above"], ["below", "below"]].forEach(([v, t]) => {
      const o = el("option", "", t);
      o.value = v;
      op.append(o);
    });
    op.setAttribute("aria-label", "Direction");
    let picked = false;
    op.addEventListener("change", () => { picked = true; });
    const input = el("input");
    Object.assign(input, { type: "number", min: "0", step: "any", required: true, placeholder: "Price", autocomplete: "off" });
    input.setAttribute("aria-label", "Alert price");
    if (current !== null) input.value = current.toFixed(decimalsFor(state.symbol, current));
    input.addEventListener("input", () => {
      if (!picked && current !== null && input.value !== "") op.value = Number(input.value) >= current ? "above" : "below";
    });
    const cancel = el("button", "btn", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => { alertFormOpen = false; renderQuoteHeader(); });
    form.append(el("span", "alert-label", "Alert when " + state.symbol + " goes"), op, input, el("button", "btn", "Set"), cancel);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const price = Number(input.value);
      if (price > 0) addAlert(state.symbol, op.value, price);
    });
    return form;
  }

  const BELL = '<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z' +
               'M10 20.5a2 2 0 0 0 4 0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>';

  // ---- Left panel: Watchlist · Portfolio · Heatmap ----
  const LEFT_VIEWS = [["watchlist", "Watchlist"], ["portfolio", "Portfolio"], ["heatmap", "Heatmap"]];

  function setLeftView(view) {
    state.leftView = LEFT_VIEWS.some(([key]) => key === view) ? view : "watchlist";
    save("leftView", state.leftView);
    $("left-switch").replaceChildren(segmented(LEFT_VIEWS, state.leftView, setLeftView));
    document.querySelectorAll(".left-view").forEach((v) => { v.hidden = v.dataset.view !== state.leftView; });
  }

  // ---- Heatmap: the watchlist as equal tiles shaded by the day's move ----
  const HEAT_CAP = 3;  // % move at which a tile reaches full color

  // Shade by blending the up/down color into the panel, so 0% fades to neutral and text stays readable in both themes.
  function heatColor(pct) {
    if (pct === null || pct === undefined || pct === 0) return "var(--bg)";
    const share = Math.round(12 + Math.min(Math.abs(pct) / HEAT_CAP, 1) * 40);  // 12–52%, keeps text above 4.5:1
    return "color-mix(in oklab, var(" + (pct > 0 ? "--up" : "--down") + ") " + share + "%, var(--panel))";
  }

  function renderHeatmap() {
    const box = $("heatmap");
    if (!state.watchlist.length) {
      box.replaceChildren(el("p", "hint", "Add symbols to the watchlist to see them here."));
      return;
    }
    const grid = el("div", "heat-grid");
    state.watchlist.forEach((w) => {
      const q = state.quotes[w.symbol];
      const pct = q ? q.change_pct : null;
      const tile = el("button", "heat-tile" + (w.symbol === state.symbol ? " active" : ""));
      tile.style.background = heatColor(pct);
      tile.title = (w.name || w.symbol) + (q ? " · " + fmtPrice(q.price, w.symbol) + " · " + fmtPct(q) : "");
      tile.append(el("span", "heat-sym", w.symbol), el("span", "heat-pct num", q ? fmtPct(q) : "–"),
                  el("span", "heat-price num", q ? fmtPrice(q.price, w.symbol) : ""));
      tile.addEventListener("click", () => selectSymbol(w.symbol, w.name));
      grid.append(tile);
    });
    const scale = el("div", "heat-scale num");
    const bar = el("div", "heat-bar");
    [-HEAT_CAP, -HEAT_CAP / 2, 0, HEAT_CAP / 2, HEAT_CAP].forEach((v) => {
      const stop = el("i");
      stop.style.background = heatColor(v);
      bar.append(stop);
    });
    scale.append(bar, el("span", "", "−" + HEAT_CAP + "%"), el("span", "", "0"), el("span", "", "+" + HEAT_CAP + "%"));
    box.replaceChildren(grid, scale, el("p", "pf-note", "Today's change for each watchlist symbol. Shading tops out at ±" +
                                                       HEAT_CAP + "%; tiles are equal size."));
  }

  // ---- Portfolio ----
  const money = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const signed = (v) => (v > 0 ? "+" : v < 0 ? "−" : "") + money(Math.abs(v));
  const signedPct = (v) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(2) + "%";

  // Portfolio values are converted into one base currency (bba.portfolio.base). Each holding's cost is taken to be
  // in the currency the symbol trades in, and converted at today's rate.
  const BASES = ["USD", "EUR", "GBP", "CHF", "JPY", "CAD", "AUD"];
  let pfBase = load("portfolio.base", "USD");
  let pfFx = { key: "", symbols: {} };  // {symbol: {currency, rate}} for the current holdings and base
  async function refreshPortfolioFx() {
    const symbols = state.portfolio.map((h) => h.symbol);
    const key = pfBase + ":" + symbols.join(",");
    if (!symbols.length || key === pfFx.key) return;
    pfFx.key = key;
    try {
      const data = await Api.portfolioFx(symbols, pfBase);
      if (pfFx.key !== key) return;
      pfFx.symbols = data.symbols;
      renderPortfolio();
    } catch (e) {
      pfFx.key = "";
      console.warn("Currency rates failed:", e);
    }
  }
  const fxRate = (symbol) => {
    const f = pfFx.symbols[symbol];
    return f && f.rate ? f.rate : null;
  };

  // Each holding valued at the latest quote; holdings without a quote or a rate yet are left out of the totals.
  function portfolioRows() {
    const rows = state.portfolio.map((h) => {
      const q = state.quotes[h.symbol];
      const rate = fxRate(h.symbol);
      if (!q || q.price === null || q.price === undefined || rate === null) return { ...h, priced: false };
      const value = h.shares * q.price * rate, paid = h.shares * h.cost * rate;
      return { ...h, priced: true, price: q.price, value, paid, day: h.shares * (q.change || 0) * rate,
               dayPct: q.change_pct || 0, total: value - paid, totalPct: paid ? (value / paid - 1) * 100 : 0 };
    });
    const priced = rows.filter((r) => r.priced);
    const sum = (key) => priced.reduce((s, r) => s + r[key], 0);
    const totals = { value: sum("value"), paid: sum("paid"), day: sum("day"), missing: rows.length - priced.length };
    totals.total = totals.value - totals.paid;
    totals.totalPct = totals.paid ? (totals.total / totals.paid) * 100 : 0;
    totals.dayPct = totals.value - totals.day ? (totals.day / (totals.value - totals.day)) * 100 : 0;
    rows.forEach((r) => { if (r.priced) r.weight = totals.value ? (r.value / totals.value) * 100 : 0; });
    return { rows: rows.sort((a, b) => (b.value || 0) - (a.value || 0)), totals };
  }

  function holdingForm(editing) {
    const form = el("form", "holding-form");
    const field = (name, placeholder, value, attrs = {}) => {
      const input = el("input");
      Object.assign(input, { name, placeholder, value: value ?? "", autocomplete: "off", spellcheck: false, ...attrs });
      input.setAttribute("aria-label", placeholder);
      return input;
    };
    const num = { type: "number", min: "0", step: "any" };
    form.append(field("symbol", "Symbol", editing && editing.symbol, { required: true }),
                field("shares", "Qty", editing && editing.shares, { ...num, required: true }),
                field("cost", "Cost", editing && editing.cost, { ...num, required: true }),
                el("button", "btn", editing ? "Save" : "Add"));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const symbol = form.symbol.value.trim().toUpperCase();
      const shares = Number(form.shares.value), cost = Number(form.cost.value);
      if (!symbol || !(shares > 0) || !(cost >= 0)) return;
      const holding = { symbol, shares, cost };
      const i = state.portfolio.findIndex((h) => h.symbol === symbol);
      if (i >= 0) state.portfolio[i] = holding;  // adding a symbol again replaces it
      else state.portfolio.push(holding);
      savePortfolio();
      refreshQuotes();
    });
    return form;
  }

  function savePortfolio() {
    save("portfolio", state.portfolio);
    renderPortfolio();
  }

  function renderPortfolio(editing) {
    refreshPortfolioFx();
    const box = $("portfolio");
    const plMode = load("portfolio.pl", "total");
    const { rows, totals } = portfolioRows();
    const children = [];

    if (rows.length) {
      const sum = el("div", "pf-totals");
      const stat = (label, value, cls) => {
        const s = el("div", "pf-stat");
        s.append(el("span", "", label), el("b", "num " + (cls || ""), value));
        return s;
      };
      sum.append(stat("Value (" + pfBase + ")", money(totals.value)),
                 stat("Today", signed(totals.day) + " (" + signedPct(totals.dayPct) + ")", dirClass(totals.day)),
                 stat("Total", signed(totals.total) + " (" + signedPct(totals.totalPct) + ")", dirClass(totals.total)));
      const bar = el("div", "pf-bar");
      bar.append(segmented([["total", "Total P/L"], ["day", "Today"]], plMode, (m) => {
        save("portfolio.pl", m);
        renderPortfolio();
      }));
      const base = el("select", "pf-base");
      base.setAttribute("aria-label", "Show values in");
      base.title = "Currency the portfolio is shown in";
      BASES.forEach((c) => {
        const o = el("option", "", c);
        o.value = c;
        o.selected = c === pfBase;
        base.append(o);
      });
      base.addEventListener("change", () => {
        pfBase = base.value;
        save("portfolio.base", pfBase);
        renderPortfolio();
      });
      bar.append(base);
      const analytics = el("button", "chip", "Analytics");
      analytics.type = "button";
      analytics.title = "Risk and return over the last year (RISK)";
      analytics.addEventListener("click", () => setPage("analytics"));
      bar.append(analytics);
      children.push(sum, bar);

      const list = el("ul", "watchlist pf-list");
      rows.forEach((r) => {
        const li = el("li", r.symbol === state.symbol ? "active" : "");
        li.tabIndex = 0;
        const pl = plMode === "day" ? [r.day, r.dayPct] : [r.total, r.totalPct];
        const sym = el("span", "sym", r.symbol);
        if (r.priced) sym.append(el("span", "pf-weight num", r.weight.toFixed(0) + "%"));
        li.append(
          sym,
          el("span", "price num", r.priced ? money(r.value) : "–"),
          el("span", "name num", shares(r.shares) + " sh"),
          el("span", "chg num " + (r.priced ? dirClass(pl[0]) : ""), r.priced ? signed(pl[0]) + " (" + signedPct(pl[1]) + ")" : ""),
        );
        if (r.priced) {
          const cur = (pfFx.symbols[r.symbol] || {}).currency || "";
          li.title = r.symbol + ": " + shares(r.shares) + " shares at " + money(r.cost) + " " + cur + ", now " + money(r.price) + " " + cur +
                     "; in " + pfBase + ": today " + signed(r.day) + ", total " + signed(r.total) +
                     ", " + r.weight.toFixed(1) + "% of the portfolio";
        }
        const actions = el("span", "pf-actions");
        const edit = el("button", "remove", "✎");
        edit.title = "Edit " + r.symbol;
        edit.addEventListener("click", (e) => { e.stopPropagation(); renderPortfolio(r); });
        const remove = el("button", "remove", "×");
        remove.title = "Remove " + r.symbol;
        remove.addEventListener("click", (e) => {
          e.stopPropagation();
          state.portfolio = state.portfolio.filter((h) => h.symbol !== r.symbol);
          savePortfolio();
        });
        actions.append(edit, remove);
        li.append(actions);
        li.addEventListener("click", () => selectSymbol(r.symbol));
        li.addEventListener("keydown", (e) => { if (e.key === "Enter") selectSymbol(r.symbol); });
        list.append(li);
      });
      children.push(list);
    } else {
      children.push(el("p", "hint", "Add a holding below: symbol, number of shares (Qty) and the average price you paid per share (Cost)."));
    }

    children.push(holdingForm(editing));
    const note = "Values in " + pfBase + ", converted at today's rates (Yahoo Finance). Costs are taken to be in " +
                 "each symbol's own currency.";
    children.push(el("p", "pf-note", totals.missing ? note + " " + totals.missing + " without a price yet." : note));
    box.replaceChildren(...children);
    if (editing) box.querySelector(".holding-form [name=shares]").focus();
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

    const actions = el("div", "quote-actions");
    const count = activeAlerts().filter((a) => a.symbol === state.symbol).length;
    const bell = el("button", "btn bell" + (count ? " on" : ""));
    bell.innerHTML = BELL;
    if (count) bell.append(el("span", "num", String(count)));
    bell.title = count ? count + " active alert" + (count > 1 ? "s" : "") + " · add another (ALRT)" : "Set a price alert (ALRT)";
    bell.setAttribute("aria-label", bell.title);
    bell.addEventListener("click", () => (alertFormOpen ? (alertFormOpen = false, renderQuoteHeader()) : openAlertForm()));
    const btn = el("button", "btn", inWatchlist(state.symbol) ? "− Watchlist" : "+ Watchlist");
    btn.addEventListener("click", () => toggleWatchlist(state.symbol, q && q.name));
    actions.append(bell, btn);
    header.append(actions);
    if (alertFormOpen) header.append(alertForm(q));
  }

  async function refreshQuote() {
    const symbol = state.symbol;
    try {
      const q = await Api.quote(symbol);
      if (symbol !== state.symbol) return;
      state.quotes[symbol] = q;
      quoteError = null;
      checkAlerts();
      // Fill in a missing watchlist name now that we know it.
      const w = state.watchlist.find((x) => x.symbol === symbol);
      if (w && !w.name && q.name) { w.name = q.name; saveWatchlists(); renderWatchlist(); }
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
    const others = state.compare.filter((c) => c.symbol !== symbol);
    showChartMessage("Loading…");
    try {
      const [bars, ...rest] = await Promise.all([Api.history(symbol, range),
                                                 ...others.map((c) => Api.history(c.symbol, range).catch(() => null))]);
      if (seq !== historySeq) return;
      compareMissing = others.filter((c, i) => !rest[i] || !rest[i].length).map((c) => c.symbol);
      renderCompare();
      const found = others.map((c, i) => ({ ...c, bars: rest[i] })).filter((c) => c.bars && c.bars.length);
      const last = bars.length ? bars[bars.length - 1].close : null;
      PriceChart.setData(bars, { intraday: range === "1D" || range === "5D", decimals: decimalsFor(symbol, last),
                                 compareWith: found.length ? { symbol, others: found } : null });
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
      btn.addEventListener("click", () => setRange(r));
      box.append(btn);
    });
  }
  function setRange(r) {
    if (r === state.range) return;
    state.range = r;
    save("range", r);
    renderRanges();
    loadHistory();
  }

  // ---- Indicators (moving averages on the chart, RSI in a strip below) ----
  const INDICATORS = [["ma20", "MA20", "ma-fast"], ["ma50", "MA50", "ma-mid"], ["ma200", "MA200", "ma-slow"],
                      ["rsi", "RSI", "rsi-val"]];

  function renderIndicators() {
    const box = $("indicators");
    box.replaceChildren();
    INDICATORS.forEach(([key, label]) => {
      const on = !!state.indicators[key];
      const btn = el("button", on ? "active" : "", label);
      btn.setAttribute("aria-pressed", String(on));
      btn.title = key === "rsi" ? "Relative Strength Index (14)"
        : label.slice(2) + "-bar moving average" + (comparing() ? " (hidden while comparing)" : "");
      btn.addEventListener("click", () => {
        state.indicators = { ...state.indicators, [key]: !on };
        save("indicators", state.indicators);
        renderIndicators();
        PriceChart.setIndicators(state.indicators);
      });
      box.append(btn);
    });
    const active = compareOpen || state.compare.length > 0;
    const cmp = el("button", active ? "active" : "", "Compare");
    cmp.setAttribute("aria-pressed", String(active));
    cmp.title = "Compare up to " + MAX_COMPARE + " symbols as % change (COMP)";
    cmp.addEventListener("click", () => (active ? closeCompare() : openCompare()));
    box.append(cmp);
  }

  // ---- Compare: other symbols as % change on the main chart ----
  const MAX_COMPARE = 4;
  let compareOpen = false;  // bar shown with no symbols yet
  let compareMissing = [];  // compared symbols with no data for this range
  const comparing = () => state.compare.some((c) => c.symbol !== state.symbol);

  function saveCompare() {
    save("compare", state.compare);
    renderIndicators();
    renderCompare();
    loadHistory();
  }
  function openCompare() {
    compareOpen = true;
    renderIndicators();
    renderCompare();
    const input = $("compare").querySelector("input");
    if (input) input.focus();
  }
  function closeCompare() {
    compareOpen = false;
    state.compare = [];
    saveCompare();
  }
  function addCompare(symbol) {
    symbol = symbol.trim().toUpperCase();
    if (!symbol || state.compare.some((c) => c.symbol === symbol)) return;
    if (state.compare.length >= MAX_COMPARE) { openCompare(); return; }
    // The lowest free slot, so the symbols already shown keep their colors.
    const slot = [0, 1, 2, 3].find((n) => !state.compare.some((c) => c.slot === n));
    state.compare.push({ symbol, slot });
    compareOpen = true;
    saveCompare();
  }
  function removeCompare(symbol) {
    state.compare = state.compare.filter((c) => c.symbol !== symbol);
    saveCompare();
  }

  function renderCompare() {
    const bar = $("compare");
    bar.hidden = !(compareOpen || state.compare.length);
    if (bar.hidden) { bar.replaceChildren(); return; }
    const main = el("span", "compare-chip");
    main.append(el("i", "swatch main"), state.symbol);
    const items = [el("span", "chips-label", "Compare"), main];
    state.compare.forEach((c) => {
      const chip = el("span", "compare-chip");
      const note = c.symbol === state.symbol ? " (on chart)" : compareMissing.includes(c.symbol) ? " (no data)" : "";
      chip.append(el("i", "swatch slot-" + c.slot), c.symbol + note);
      const x = el("button", "compare-remove", "\u00d7");
      x.title = "Remove " + c.symbol;
      x.addEventListener("click", () => removeCompare(c.symbol));
      chip.append(x);
      items.push(chip);
    });
    if (state.compare.length < MAX_COMPARE) {
      const input = el("input");
      input.placeholder = "Add symbol…";
      input.setAttribute("aria-label", "Add a symbol to compare");
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") addCompare(input.value);
        else if (e.key === "Escape" && !state.compare.length) closeCompare();
      });
      items.push(input);
    }
    bar.replaceChildren(...items);
  }

  function renderLegend(bar) {
    const legend = $("legend");
    legend.replaceChildren();
    if (!bar) return;
    if (bar.compare) {
      bar.compare.forEach((c, i) => {
        legend.append(i ? "  " : "", el("i", "swatch " + (c.slot === null ? "main" : "slot-" + c.slot)),
                      c.symbol + " " + (c.value === null ? "–" : signedNum(c.value, 2) + "%"));
      });
      return;
    }
    const p = (v) => fmtPrice(v, state.symbol);
    const parts = ["O " + p(bar.open), "H " + p(bar.high), "L " + p(bar.low), "C " + p(bar.close)];
    if (bar.volume) parts.push("V " + fmtCompact(bar.volume));
    legend.append(parts.join("  "));
    INDICATORS.forEach(([key, label, cls]) => {
      if (!(key in bar)) return;
      const v = bar[key];
      legend.append("  ", el("span", cls, label + " " + (v === null ? "–" : key === "rsi" ? v.toFixed(1) : p(v))));
    });
  }

  // ---- Selection ----
  function selectSymbol(symbol, name) {
    setPage(null);  // picking a ticker (search, snapshot strip, screener row) goes back to the markets view
    symbol = symbol.toUpperCase();
    state.symbol = symbol;
    save("symbol", symbol);
    state.pendingName = name || "";
    quoteError = null;
    alertFormOpen = false;
    renderQuoteHeader();
    renderWatchlist();
    renderPortfolio();
    renderIndicators();
    renderCompare();
    refreshQuote();
    loadHistory();
    // News (ticker toggle) and the Company tab follow the selected symbol.
    if ((currentTab === "news" || currentTab === "company") && started) showTab(currentTab);
  }

  // ---- Side tabs ----
  const TAB_PHASE = { research: 4 };
  const TABS = ["news", "calendar", "macro", "company", "research"];
  let currentTab = load("tab", "news");
  if (currentTab === "fundamentals") currentTab = "company";  // the tab's old name
  if (!TABS.includes(currentTab)) currentTab = "news";
  let tabSeq = 0;  // bumps on every tab render so late responses for an old tab are dropped

  document.querySelectorAll(".tabs button").forEach((btn) => {
    btn.addEventListener("click", () => showTab(btn.dataset.tab));
  });
  function showTab(tab) {
    currentTab = tab;
    save("tab", tab);
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    const seq = ++tabSeq;
    const body = $("tab-body");
    body.scrollTop = 0;
    if (tab === "news") renderNews(body, seq);
    else if (tab === "calendar") renderCalendar(body, seq);
    else if (tab === "macro") renderMacro(body, seq);
    else if (tab === "company") renderCompany(body, seq);
    else body.replaceChildren(el("p", "muted", "Coming in Phase " + TAB_PHASE[tab] + "."));
  }
  const stale = (seq) => seq !== tabSeq;

  function link(href, cls, text) {
    const a = el("a", cls, text);
    if (/^https?:\/\//i.test(href || "")) a.href = href;  // a javascript: link from a feed would run in the app
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }
  function segmented(options, value, onPick) {
    const box = el("div", "segmented");
    box.setAttribute("role", "group");
    options.forEach(([key, label]) => {
      const btn = el("button", key === value ? "active" : "", label);
      btn.setAttribute("aria-pressed", String(key === value));
      btn.addEventListener("click", () => { if (key !== value) onPick(key); });
      box.append(btn);
    });
    return box;
  }

  // ---- News ----
  function fmtAgo(iso) {
    if (!iso) return "";
    const mins = Math.round((Date.now() - new Date(iso)) / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return mins + "m ago";
    if (mins < 24 * 60) return Math.round(mins / 60) + "h ago";
    return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  }

  async function renderNews(body, seq) {
    const mode = load("news.mode", "market");
    const bar = el("div", "tab-toolbar");
    bar.append(segmented([["market", "Markets"], ["ticker", state.symbol]], mode, (m) => {
      save("news.mode", m);
      showTab("news");
    }));
    const list = el("ul", "news");
    body.replaceChildren(bar, list, el("p", "muted", "Loading…"));
    try {
      const items = await Api.news(mode === "ticker" ? state.symbol : "");
      if (stale(seq)) return;
      body.lastChild.remove();
      if (!items.length) body.append(el("p", "muted", "No recent news."));
      items.forEach((n) => {
        const li = el("li");
        const meta = el("div", "news-meta");
        meta.append(el("span", "news-source", n.source), el("span", "", fmtAgo(n.published)));
        if (n.published) meta.lastChild.title = new Date(n.published).toLocaleString();
        li.append(meta, link(n.url, "news-title", n.title));
        if (n.summary) li.append(el("p", "news-summary", n.summary));
        list.append(li);
      });
    } catch (e) {
      if (!stale(seq)) body.lastChild.textContent = "News unavailable right now.";
    }
  }

  // ---- Economic calendar (Forex Factory feed) ----
  const IMPACT_LEVELS = { High: 3, Medium: 2, Low: 1, Holiday: 0 };
  const CAL_CURRENCIES = ["USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "CNY"];

  function impactMark(impact) {
    const mark = el("span", "impact impact-" + impact.toLowerCase());
    mark.title = impact + (impact === "Holiday" ? "" : " impact");
    for (let i = 1; i <= 3; i++) mark.append(el("i", i <= IMPACT_LEVELS[impact] ? "on" : ""));
    return mark;
  }

  function chipRow(label, options, selected, onChange) {
    const row = el("div", "chips");
    row.append(el("span", "chips-label", label));
    options.forEach((opt) => {
      const chip = el("button", "chip" + (selected.includes(opt) ? " active" : ""), opt);
      chip.setAttribute("aria-pressed", String(selected.includes(opt)));
      chip.addEventListener("click", () => {
        onChange(selected.includes(opt) ? selected.filter((x) => x !== opt) : [...selected, opt]);
      });
      row.append(chip);
    });
    return row;
  }

  async function renderCalendar(body, seq) {
    const filters = load("calendar", { impacts: ["High", "Medium"], currencies: [] });
    const setFilters = (patch) => { save("calendar", { ...filters, ...patch }); showTab("calendar"); };
    const head = el("div", "tab-toolbar cal-filters");
    head.append(
      chipRow("Impact", Object.keys(IMPACT_LEVELS), filters.impacts, (impacts) => setFilters({ impacts })),
      chipRow("Currency", CAL_CURRENCIES, filters.currencies, (currencies) => setFilters({ currencies })),
    );
    body.replaceChildren(head, el("p", "muted", "Loading…"));

    let events;
    try {
      events = await Api.calendar();
    } catch (e) {
      if (!stale(seq)) body.lastChild.textContent = "Calendar unavailable right now.";
      return;
    }
    if (stale(seq)) return;
    body.lastChild.remove();

    // Empty filter = everything. "All" events (e.g. G20 meetings) show whenever currencies are filtered.
    const shown = events.filter((e) =>
      (!filters.impacts.length || filters.impacts.includes(e.impact)) &&
      (!filters.currencies.length || filters.currencies.includes(e.country) || e.country === "All"));
    if (!shown.length) { body.append(el("p", "muted", "No events match these filters this week.")); return; }

    const now = Date.now();
    const next = shown.find((e) => new Date(e.date) >= now);
    const table = el("div", "cal");
    const cols = el("div", "cal-row cal-cols");
    ["Time", "", "", "Event", "Fcst", "Prev"].forEach((c) => cols.append(el("span", "", c)));
    head.append(cols);  // inside the sticky toolbar so the column labels stay visible
    let day = null, scrollTo = null;
    shown.forEach((e) => {
      const when = new Date(e.date);
      const dayLabel = when.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
      if (dayLabel !== day) {
        day = dayLabel;
        const isToday = when.toDateString() === new Date().toDateString();
        const dh = el("div", "cal-day", dayLabel + (isToday ? " · Today" : ""));
        table.append(dh);
        if (isToday) scrollTo = dh;
      }
      const row = el("div", "cal-row" + (when < now ? " past" : "") + (e === next ? " next" : ""));
      const time = e.impact === "Holiday" ? "All day"
        : when.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
      row.append(el("span", "num", time), el("span", "ccy", e.country), impactMark(e.impact),
                 el("span", "cal-title", e.title), el("span", "num", e.forecast || "–"),
                 el("span", "num", e.previous || "–"));
      row.title = e.title;
      table.append(row);
    });
    body.append(table, el("p", "source-note", "Times in your local time zone. Source: Forex Factory weekly feed (no actuals)."));
    if (scrollTo) body.scrollTop = scrollTo.offsetTop - head.offsetHeight;  // offsets are relative to .tab-body
  }

  // ---- Macro (FRED) ----
  function fmtMacro(value, units) {
    return value.toFixed(2) + (units === "%" ? "%" : units ? " " + units : "");
  }
  function fmtObsDate(iso, frequency) {
    const d = new Date(iso + "T00:00:00");
    if (frequency === "Q") return "Q" + (Math.floor(d.getMonth() / 3) + 1) + " " + d.getFullYear();
    if (frequency === "M") return d.toLocaleDateString("en-GB", { month: "short", year: "numeric" });
    return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  }

  function macroTile(s) {
    const obs = s.observations;
    const tile = el("article", "macro-tile");
    const title = el("div", "macro-head");
    title.append(el("span", "macro-title", s.title), link(s.url, "macro-src", "FRED ↗"));
    const value = el("div", "macro-value num");
    const sub = el("div", "macro-sub num");
    const spark = el("div", "spark");
    tile.append(title, value, sub, spark);
    if (!obs.length) { value.textContent = "–"; return tile; }

    const last = obs[obs.length - 1], prev = obs[obs.length - 2];
    function showLatest() {
      value.textContent = fmtMacro(last.value, s.units);
      let text = fmtObsDate(last.date, s.frequency);
      if (prev) {
        const diff = last.value - prev.value;
        // Every default series is a percentage, so changes are in percentage points.
        text += " · " + (diff > 0 ? "+" : "") + diff.toFixed(2) + (s.units === "%" ? " pp" : "") + " vs prior";
      }
      sub.textContent = text;
    }
    showLatest();
    const range = el("div", "spark-range");
    range.append(el("span", "", obs[0].date.slice(0, 4)), el("span", "", last.date.slice(0, 4)));
    tile.append(range);
    Sparkline.render(spark, obs, (p) => {
      if (!p) { showLatest(); return; }
      value.textContent = fmtMacro(p.value, s.units);
      sub.textContent = fmtObsDate(p.date, s.frequency);
    });
    return tile;
  }

  // ---- Yield curve (US Treasury, no key) ----
  const CURVES = [["latest", "Latest", "now"], ["month_ago", "1 month ago", "month"], ["year_ago", "1 year ago", "year"]];
  const fmtPp = (v) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(2) + " pp";

  function yieldCurveTile(c) {
    const tile = el("article", "macro-tile");
    const head = el("div", "macro-head");
    head.append(el("span", "macro-title", "US Treasury yield curve"), link(c.url, "macro-src", "Treasury ↗"));
    const value = el("div", "macro-value num");
    const sub = el("div", "macro-sub num");
    const shown = CURVES.filter(([key]) => c[key]);
    const legend = el("div", "curve-legend");
    shown.forEach(([key, label, cls]) => {
      const item = el("span");
      item.append(el("i", cls), label + " (" + fmtDay(c[key].date) + ")");
      legend.append(item);
    });
    const chart = el("div", "curve");
    tile.append(head, value, sub, chart, legend);

    const { spreads } = c;
    const spreadText = [spreads["10y_2y"] !== null && "10Y–2Y " + fmtPp(spreads["10y_2y"]),
                        spreads["10y_3m"] !== null && "10Y–3M " + fmtPp(spreads["10y_3m"])].filter(Boolean).join(" · ");
    function showLatest() {
      const ten = c.latest.yields["10Y"];
      value.replaceChildren((ten === undefined ? "–" : "10Y " + ten.toFixed(2) + "%"));
      if (c.inverted) value.append(el("span", "curve-flag", "Inverted"));
      sub.textContent = spreadText;
    }
    showLatest();
    YieldChart.render(chart, c.maturities, shown.map(([key, , cls]) => ({
      cls, values: c.maturities.map((m) => c[key].yields[m] ?? null),
    })), (i) => {
      if (i === null) { showLatest(); return; }
      const m = c.maturities[i];
      const pct = (key) => (c[key] && c[key].yields[m] !== undefined ? c[key].yields[m].toFixed(2) + "%" : "–");
      value.textContent = m + " " + pct("latest");
      sub.textContent = shown.slice(1).map(([key, label]) => label + " " + pct(key)).join(" · ");
    });
    return tile;
  }

  async function renderMacro(body, seq) {
    const top = el("div", "macro-grid");
    const curveSlot = el("article", "macro-tile");
    curveSlot.append(el("div", "macro-title", "US Treasury yield curve"), el("p", "muted", "Loading…"));
    top.append(curveSlot);
    const curveNote = el("p", "source-note", "Yield curve: US Department of the Treasury, par yields, updated each " +
                                             "business day in the late afternoon (New York). A curve is inverted when " +
                                             "short rates sit above the 10-year, which has often come before recessions.");
    body.replaceChildren(top, curveNote, el("p", "muted", "Loading…"));
    Api.yieldCurve().then((c) => { if (!stale(seq)) curveSlot.replaceWith(yieldCurveTile(c)); },
                          () => { if (!stale(seq)) curveSlot.lastChild.textContent = "Unavailable right now."; });
    let list;
    try {
      list = await Api.macroList();
    } catch (e) {
      if (!stale(seq)) body.lastChild.textContent = "Macro data unavailable right now.";
      return;
    }
    if (stale(seq)) return;
    body.lastChild.remove();
    if (!list.configured) {
      const help = el("div", "setup-note");
      const p1 = el("p", "", "Macro data comes from FRED, which needs a free API key. ");
      p1.append(link("https://fred.stlouisfed.org/docs/api/api_key.html", "", "Get a key"), ".");
      const p2 = el("p", "", "Then add it to ");
      p2.append(el("code", "", ".env"), " as ", el("code", "", "FRED_API_KEY=…"), " and restart the server.");
      help.append(p1, p2);
      body.append(help);
      return;
    }
    const grid = el("div", "macro-grid");
    body.append(grid);
    // One tile per series, filled in as each response arrives.
    list.series.forEach(async (meta) => {
      const slot = el("article", "macro-tile");
      slot.append(el("div", "macro-title", meta.title), el("p", "muted", "Loading…"));
      grid.append(slot);
      try {
        const s = await Api.macro(meta.id);
        if (!stale(seq)) slot.replaceWith(macroTile(s));
      } catch (e) {
        if (!stale(seq)) slot.lastChild.textContent = "Unavailable right now.";
      }
    });
    body.append(el("p", "source-note", "Source: Federal Reserve Bank of St. Louis (FRED). Last 5 years."));
  }

  // ---- Fundamentals (SEC EDGAR) ----
  const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 2 });
  const FUND_METRICS = [
    ["revenue", "Revenue", "money"], ["net_income", "Net income", "money"], ["eps", "Diluted EPS", "eps"],
    ["gross_margin", "Gross margin", "pct"], ["operating_margin", "Operating margin", "pct"],
    ["net_margin", "Net margin", "pct"],
  ];

  function fmtFund(value, kind) {
    if (value === null || value === undefined) return "–";
    if (kind === "money") return usd.format(value);
    if (kind === "eps") return "$" + value.toFixed(2);
    return value.toFixed(1) + "%";
  }
  function fmtPeriod(row, period) {
    const end = new Date(row.end + "T00:00:00");
    if (period === "annual") return "FY" + end.getFullYear();
    return end.toLocaleDateString("en-US", { month: "short", year: "numeric" });
  }
  // Change vs the same period a year earlier: % for amounts, percentage points for margins.
  function fmtYoY(value, prior, kind) {
    if (value === null || value === undefined || prior === null || prior === undefined) return "";
    if (kind === "pct") {
      const diff = value - prior;
      return (diff > 0 ? "+" : "") + diff.toFixed(1) + " pp YoY";
    }
    if (prior <= 0) return "";
    const pct = (value / prior - 1) * 100;
    return (pct > 0 ? "+" : "") + pct.toFixed(1) + "% YoY";
  }

  function fundTile(rows, period, [key, title, kind]) {
    const tile = el("article", "macro-tile");
    const value = el("div", "macro-value num");
    const sub = el("div", "macro-sub num");
    const spark = el("div", "spark");
    tile.append(el("div", "macro-title", title), value, sub, spark);
    const lag = period === "annual" ? 1 : 4;
    const show = (i) => {
      const row = rows[i], prior = rows[i - lag];
      const yoy = prior ? fmtYoY(row[key], prior[key], kind) : "";
      value.textContent = fmtFund(row[key], kind);
      sub.textContent = (period === "annual" ? "" : "Qtr to ") + fmtPeriod(row, period) + (yoy ? " · " + yoy : "");
    };
    const last = rows.length - 1;
    show(last);
    const points = rows.map((r, i) => ({ date: r.end, value: r[key], i })).filter((p) => p.value !== null);
    Sparkline.render(spark, points, (p) => show(p ? p.i : last));
    if (points.length) {
      const range = el("div", "spark-range");
      range.append(el("span", "", fmtPeriod(rows[points[0].i], period)),
                   el("span", "", fmtPeriod(rows[points[points.length - 1].i], period)));
      tile.append(range);
    }
    return tile;
  }

  function filingsList(filings) {
    const list = el("ul", "filings");
    filings.forEach((f) => {
      const li = el("li");
      li.append(el("span", "form num", f.form), link(f.url, "filing-title", f.description),
                el("span", "filing-date num", f.filed));
      if (f.period) li.title = "Period " + f.period;
      list.append(li);
    });
    return list;
  }

  // SEC-based views share these messages when the request fails.
  function secError(err, symbol, what) {
    return err.status === 404
      ? what + " cover companies that file with the SEC (US-listed stocks), and " + symbol + " isn't one."
      : err.status === 503 ? "Add SEC_USER_AGENT to .env to see " + what.toLowerCase() + "."
      : what + " unavailable right now.";
  }

  async function renderFinancials(body, seq, bar) {
    const symbol = state.symbol;
    const period = load("fund.period", "annual");
    body.replaceChildren(bar, el("p", "muted", "Loading…"));
    const [fund, filings] = await Promise.allSettled([Api.fundamentals(symbol), Api.filings(symbol)]);
    if (stale(seq)) return;
    if (fund.status === "rejected") {
      body.lastChild.textContent = secError(fund.reason, symbol, "Fundamentals");
      return;
    }
    const { profile, annual, quarterly } = fund.value;
    bar.append(segmented([["annual", "Annual"], ["quarterly", "Quarterly"]], period, (p) => {
      save("fund.period", p);
      showTab("company");
    }));
    const head = el("div", "fund-head");
    const name = el("div", "fund-name");
    name.append(el("strong", "", profile.name), link(profile.url, "macro-src", "EDGAR ↗"));
    const meta = [profile.industry, profile.exchange, profile.fiscal_year_end && "FY ends " + profile.fiscal_year_end];
    head.append(name, el("div", "fund-meta", meta.filter(Boolean).join(" · ")));
    body.replaceChildren(bar, head);

    const rows = period === "annual" ? annual : quarterly;
    if (rows.length) {
      const grid = el("div", "macro-grid");
      FUND_METRICS.forEach((m) => { if (rows.some((r) => r[m[0]] !== null)) grid.append(fundTile(rows, period, m)); });
      body.append(grid);
    } else {
      body.append(el("p", "muted", "No US-GAAP figures in this company's filings (foreign filers often report under IFRS)."));
    }

    body.append(el("h3", "fund-section", "Recent filings"));
    if (filings.status === "fulfilled" && filings.value.length) body.append(filingsList(filings.value));
    else body.append(el("p", "muted", filings.status === "fulfilled" ? "No recent filings." : "Filings unavailable right now."));
    body.append(el("p", "source-note", "Source: SEC EDGAR filings and XBRL data. Figures in USD. Where a company " +
                                       "only reports the full year, Q4 is the year minus Q1–Q3."));
  }

  // ---- Ownership: insider trades (SEC Form 4) ----
  const MARKET_TRADES = ["P", "S"];  // open-market buys and sales; awards, exercises and tax sales are routine
  const shares = (n) => n.toLocaleString("en-US", { maximumFractionDigits: 0 });

  function fmtDay(iso) {
    const d = new Date(iso + "T00:00:00");
    const opts = { month: "short", day: "numeric" };
    if (d.getFullYear() !== new Date().getFullYear()) opts.year = "2-digit";
    return d.toLocaleDateString("en-US", opts);
  }

  function tradeRow(t) {
    const li = el("li");
    const who = el("div", "trade-who");
    who.append(link(t.url, "trade-owner", t.owner), el("div", "trade-role", t.role));
    const amount = el("div", "trade-amt num");
    const sign = t.shares === null ? "" : t.acquired ? "+" : "−";
    amount.append(el("div", "", t.type + " " + (t.shares === null ? "–" : sign + shares(t.shares))),
                  el("div", "trade-sub", t.price ? "@ " + t.price.toFixed(2) + " · " + usd.format(t.value) : ""));
    li.append(el("span", "filing-date num", fmtDay(t.date)), who, amount);
    if (t.owned_after !== null) li.title = "Owns " + shares(t.owned_after) + " shares after this trade";
    return li;
  }

  async function renderOwnership(body, seq, bar) {
    const symbol = state.symbol;
    const showAll = load("insiders.all", false);
    body.replaceChildren(bar, el("p", "muted", "Loading…"));
    const [ins, hds] = await Promise.allSettled([Api.insiders(symbol), Api.holders(symbol)]);
    if (stale(seq)) return;
    body.lastChild.remove();
    renderHolders(body, hds, symbol);
    body.append(section("insiders", "Insider trades"));
    if (ins.status === "fulfilled") {
      const ALL = "Awards, exercises, tax";
      const filter = chipRow("Include", [ALL], showAll ? [ALL] : [], (sel) => {
        save("insiders.all", sel.length > 0);
        pendingSection = "insiders";  // stay on this section after the re-render
        showTab("company");
      });
      filter.classList.add("insider-filter");
      body.append(filter);
      renderInsiders(body, ins.value, showAll);
    }
    else body.append(el("p", "muted", secError(ins.reason, symbol, "Insider trades")));
    scrollToPending();
  }

  function renderInsiders(body, trades, showAll) {
    const ofCode = (code) => trades.filter((t) => t.code === code);
    const total = (code) => ofCode(code).reduce((sum, t) => sum + (t.value || 0), 0);
    const summary = el("div", "trade-summary num");
    summary.append(el("span", "", "Buys " + usd.format(total("P")) + " (" + ofCode("P").length + ")"),
                   el("span", "", "Sales " + usd.format(total("S")) + " (" + ofCode("S").length + ")"));
    body.append(summary);

    const shown = showAll ? trades : trades.filter((t) => MARKET_TRADES.includes(t.code));
    if (shown.length) {
      const list = el("ul", "filings trades");
      shown.forEach((t) => list.append(tradeRow(t)));
      body.append(list);
    } else {
      body.append(el("p", "muted", trades.length ? "No open-market buys or sales in the latest filings."
                                                 : "No recent Form 4 filings."));
    }
    const since = trades.length ? " since " + fmtDay(trades[trades.length - 1].date) : "";
    body.append(el("p", "source-note", "Source: the latest 20 SEC Form 4 filings" + since + ". Common stock only; " +
                                       "options and other derivatives are left out. Click a name to open the filing."));
  }

  // ---- Ownership: big investors (Yahoo, from 13F and fund filings) ----
  const HOLDER_VIEWS = [["institutions", "Institutions"], ["funds", "Funds"]];

  function holderRow(h, currency) {
    const li = el("li");
    const who = el("div", "trade-who");
    who.append(el("div", "trade-owner", h.holder),
               el("div", "trade-role num", (h.shares === null ? "–" : fmtCompact(h.shares)) + " shares · as of " +
                                           fmtDay(h.reported)));
    const amount = el("div", "trade-amt num");
    amount.append(el("div", "", fmtMoney(h.value, currency, true)),
                  el("div", "trade-sub", h.change_pct === null ? "" : signedNum(h.change_pct, 1) + "% vs prior"));
    li.append(el("span", "filing-date num", h.pct_held === null ? "–" : h.pct_held.toFixed(2) + "%"), who, amount);
    return li;
  }

  function renderHolders(body, result, symbol) {
    body.append(section("holders", "Big investors"));
    if (result.status === "rejected") {
      body.append(el("p", "muted", result.reason.status === 404
        ? "Holder data covers company stocks, and " + symbol + " isn't one." : "Holder data unavailable right now."));
      return;
    }
    const { summary, currency } = result.value;
    if (summary) {
      const parts = [summary.institutions_pct !== null && "Institutions hold " + summary.institutions_pct.toFixed(1) + "%" +
                       (summary.institutions_count ? " (" + summary.institutions_count.toLocaleString("en-US") + " holders)" : ""),
                     summary.insiders_pct !== null && "Insiders " + summary.insiders_pct.toFixed(1) + "%"];
      body.append(el("div", "trade-summary num", parts.filter(Boolean).join(" · ")));
    }
    const view = HOLDER_VIEWS.some(([k]) => k === load("holders.view")) ? load("holders.view") : "institutions";
    const list = el("ul", "filings trades holders");
    const fill = (v) => {
      const rows = result.value[v];
      list.replaceChildren(...rows.map((h) => holderRow(h, currency)));
      if (!rows.length) list.append(el("li", "muted", "No data."));
    };
    const pick = el("div", "holders-switch");
    const draw = (v) => {
      save("holders.view", v);
      pick.replaceChildren(segmented(HOLDER_VIEWS, v, draw));
      fill(v);
    };
    draw(view);
    body.append(pick, list,
                el("p", "source-note", "Source: Yahoo Finance, from the latest 13F and fund filings, so dates differ per " +
                                       "holder and can be months old. Top 10 shown; % is the share of all stock."));
  }

  // ---- Earnings: next date, EPS vs estimates, dividends, analyst ratings (Yahoo) ----
  const RATINGS = [["strong_buy", "Strong buy"], ["buy", "Buy"], ["hold", "Hold"], ["sell", "Sell"],
                   ["strong_sell", "Strong sell"]];
  let pendingSection = null;  // set by DVD/ANR so the view scrolls to that section once rendered

  function fmtMoney(value, currency, compact) {
    if (value === null || value === undefined) return "–";
    return value.toLocaleString("en-US", { style: "currency", currency: currency || "USD",
                                           notation: compact ? "compact" : "standard", maximumFractionDigits: 2 });
  }
  const signedNum = (n, digits) => (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n).toFixed(digits);
  function daysUntil(iso) {
    const days = Math.round((new Date(iso + "T00:00:00") - new Date().setHours(0, 0, 0, 0)) / 86400000);
    return days === 0 ? "today" : days === 1 ? "tomorrow" : days > 0 ? "in " + days + " days" : "";
  }
  function scrollToPending() {
    if (!pendingSection) return;
    const target = $("sec-" + pendingSection);
    pendingSection = null;
    if (target) target.scrollIntoView({ block: "start" });
  }
  function section(id, title) {
    const h = el("h3", "fund-section", title);
    h.id = "sec-" + id;
    return h;
  }

  function nextEarningsTile(next, currency) {
    const tile = el("article", "macro-tile");
    const range = next.eps_low !== null && next.eps_high !== null
      ? " (" + next.eps_low.toFixed(2) + "–" + next.eps_high.toFixed(2) + ")" : "";
    const parts = [next.eps_estimate !== null && "EPS est. " + next.eps_estimate.toFixed(2) + range,
                   next.revenue_estimate !== null && "Revenue est. " + fmtMoney(next.revenue_estimate, currency, true)];
    tile.append(el("div", "macro-title", "Next earnings"),
                el("div", "macro-value num", [fmtDay(next.date), daysUntil(next.date)].filter(Boolean).join(" · ")),
                el("div", "macro-sub num", parts.filter(Boolean).join(" · ")));
    return tile;
  }

  function earningsTable(history) {
    const list = el("ul", "filings eps-table num");
    const head = el("li", "eps-cols");
    ["Reported", "Estimate", "Actual", "Surprise"].forEach((t) => head.append(el("span", "", t)));
    list.append(head);
    history.slice().reverse().forEach((r) => {
      const li = el("li");
      li.append(el("span", "filing-date", fmtDay(r.date)),
                el("span", "", r.eps_estimate === null ? "–" : r.eps_estimate.toFixed(2)),
                el("span", "", r.eps_actual.toFixed(2)),
                el("span", "", r.surprise_pct === null ? "–" : signedNum(r.surprise_pct, 1) + "%"));
      list.append(li);
    });
    return list;
  }

  function dividendTile(div, currency) {
    const tile = el("article", "macro-tile");
    const sub = [div.yield_pct !== null && "Yield " + div.yield_pct.toFixed(2) + "%",
                 div.payout_pct !== null && "Payout " + div.payout_pct.toFixed(0) + "% of earnings",
                 div.ex_date && "Ex-date " + fmtDay(div.ex_date)];
    const value = el("div", "macro-value num", div.rate === null ? "–" : fmtMoney(div.rate, currency) + " / yr");
    const note = el("div", "macro-sub num", sub.filter(Boolean).join(" · "));
    const spark = el("div", "spark");
    tile.append(el("div", "macro-title", "Dividend"), value, note, spark);
    const points = div.payments.map((p) => ({ date: p.date, value: p.amount }));
    Sparkline.render(spark, points, (p) => {
      note.textContent = p ? fmtMoney(p.value, currency) + " paid " + fmtDay(p.date) : sub.filter(Boolean).join(" · ");
    });
    if (points.length > 1) {
      const range = el("div", "spark-range");
      range.append(el("span", "", fmtDay(points[0].date)), el("span", "", fmtDay(points[points.length - 1].date)));
      tile.append(range);
    }
    return tile;
  }

  function ratingBars(counts, prior) {
    const max = Math.max(...RATINGS.map(([k]) => counts[k]), 1);
    const box = el("div", "ratings");
    RATINGS.forEach(([key, label]) => {
      const bar = el("div", "rating-bar");
      const fill = el("i");
      fill.style.width = (counts[key] / max) * 100 + "%";
      bar.append(fill);
      const diff = prior ? counts[key] - prior[key] : 0;
      const count = el("span", "num", String(counts[key]));
      if (diff) count.append(el("small", "", " " + signedNum(diff, 0)));
      box.append(el("span", "rating-label", label), bar, count);
    });
    return box;
  }

  // Low–high band with the mean target and the current price marked on it.
  function targetRange(t, currency) {
    const wrap = el("div", "target");
    const vs = t.current ? " (" + signedNum((t.mean / t.current - 1) * 100, 1) + "% vs price)" : "";
    wrap.append(el("div", "target-head num", "Mean target " + fmtMoney(t.mean, currency) + vs));
    if (t.low !== null && t.high !== null && t.high > t.low) {
      const band = el("div", "target-band");
      const pos = (v) => Math.min(100, Math.max(0, (v - t.low) / (t.high - t.low) * 100)) + "%";
      [["mean", t.mean, "Mean target"], ["price", t.current, "Current price"]].forEach(([cls, v, title]) => {
        if (v === null) return;
        const mark = el("i", cls);
        mark.style.left = pos(v);
        mark.title = title + " " + fmtMoney(v, currency);
        band.append(mark);
      });
      const ends = el("div", "spark-range");
      const key = el("span", "target-key");
      key.append(el("i", "mean"), "Mean", el("i", "price"), "Price");
      ends.append(el("span", "", "Low " + fmtMoney(t.low, currency)), key,
                  el("span", "", "High " + fmtMoney(t.high, currency)));
      wrap.append(band, ends);
    }
    return wrap;
  }

  function ratingChanges(changes, currency) {
    const list = el("ul", "filings trades");
    changes.forEach((c) => {
      const li = el("li");
      const who = el("div", "trade-who");
      const grade = c.from_grade && c.from_grade !== c.to_grade ? c.from_grade + " → " + c.to_grade : c.to_grade;
      who.append(el("div", "trade-owner", c.firm), el("div", "trade-role", [c.action, grade].filter(Boolean).join(" · ")));
      const target = el("div", "trade-amt num");
      target.append(el("div", "", c.target ? fmtMoney(c.target, currency) : "–"),
                    el("div", "trade-sub", c.prior_target && c.prior_target !== c.target
                                           ? "from " + fmtMoney(c.prior_target, currency) : ""));
      li.append(el("span", "filing-date num", fmtDay(c.date)), who, target);
      list.append(li);
    });
    return list;
  }

  async function renderEarnings(body, seq, bar) {
    const symbol = state.symbol;
    body.replaceChildren(bar, el("p", "muted", "Loading…"));
    const [ern, anr] = await Promise.allSettled([Api.earnings(symbol), Api.analysts(symbol)]);
    if (stale(seq)) return;
    if (ern.status === "rejected" && anr.status === "rejected") {
      body.lastChild.textContent = ern.reason.status === 404
        ? "Earnings and analyst data cover company stocks, and " + symbol + " isn't one."
        : "Earnings data unavailable right now.";
      return;
    }
    body.replaceChildren(bar);

    const e = ern.status === "fulfilled" ? ern.value : null;
    body.append(section("earnings", "Earnings"));
    // Yahoo can keep a date that has passed until the next one is announced.
    const next = e && e.next && e.next.date >= new Date().toLocaleDateString("en-CA") ? e.next : null;
    if (e && (next || e.history.length)) {
      if (next) {
        const grid = el("div", "macro-grid");
        grid.append(nextEarningsTile(next, e.currency));
        body.append(grid);
      }
      if (e.history.length) body.append(earningsTable(e.history));
    } else {
      body.append(el("p", "muted", e ? "No earnings data." : "Earnings unavailable right now."));
    }

    body.append(section("dividends", "Dividends"));
    if (e && e.dividends) {
      const grid = el("div", "macro-grid");
      grid.append(dividendTile(e.dividends, e.currency));
      body.append(grid);
    } else {
      body.append(el("p", "muted", e ? symbol + " doesn't pay a dividend." : "Dividends unavailable right now."));
    }

    const a = anr.status === "fulfilled" ? anr.value : null;
    body.append(section("analysts", "Analyst ratings"));
    if (a && a.counts) {
      const total = RATINGS.reduce((sum, [k]) => sum + a.counts[k], 0);
      const consensus = a.consensus ? a.consensus.replace("_", " ") : "";
      body.append(el("div", "trade-summary", (consensus ? "Consensus " + consensus + " · " : "") + total +
                                             " ratings this month (change vs last month)"),
                  ratingBars(a.counts, a.prior_counts));
    }
    if (a && a.targets && a.targets.mean !== null) body.append(targetRange(a.targets, a.currency));
    if (a && a.changes.length) {
      body.append(section("changes", "Upgrades and downgrades"), ratingChanges(a.changes, a.currency));
    }
    if (!a || !(a.counts || a.targets || a.changes.length)) {
      body.append(el("p", "muted", a ? "No analyst coverage." : "Analyst ratings unavailable right now."));
    }

    body.append(el("p", "source-note", "Source: Yahoo Finance (unofficial, may be delayed or incomplete). " +
                                       "EPS is as reported by Yahoo and can differ from GAAP EPS in the Financials view."));
    scrollToPending();
  }

  // ---- Options: chain per expiry and the expected move (Yahoo) ----
  const NEAR_STRIKES = 8;  // strikes shown on each side of the price unless "all" is picked
  let optionExpiry = null;  // {symbol, expiry} picked in the dropdown; expiries differ per symbol

  function fmtExpiry(iso) {
    return new Date(iso + "T00:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  }
  function fmtOpt(value) {
    return value === null || value === undefined ? "–" : value.toFixed(2);
  }

  function expectedMoveTile(o) {
    const m = o.expected_move;
    const tile = el("article", "macro-tile");
    const days = m.days === 0 ? "today" : m.days === 1 ? "1 day" : m.days + " days";
    const sub = ["Range " + fmtMoney(m.low, o.currency) + "–" + fmtMoney(m.high, o.currency),
                 m.iv !== null && "IV " + m.iv.toFixed(1) + "%", "from the " + m.strike + " straddle"];
    tile.append(el("div", "macro-title", "Expected move by " + fmtExpiry(o.expiry) + " (" + days + ")"),
                el("div", "macro-value num", "±" + fmtMoney(m.move, o.currency) + " (±" + m.move_pct.toFixed(1) + "%)"),
                el("div", "macro-sub num", sub.filter(Boolean).join(" · ")));
    return tile;
  }

  // Calls on the left, puts on the right, mirrored around the strike; in-the-money cells are shaded.
  function chainTable(o, showAll) {
    const list = el("ul", "filings chain num");
    const head = el("li", "eps-cols");
    ["OI", "Bid", "Ask", "Strike", "Bid", "Ask", "OI"].forEach((t) => head.append(el("span", "", t)));
    const sides = el("li", "eps-cols chain-sides");
    sides.append(el("span", "", "Calls"), el("span", "", "Puts"));
    list.append(sides, head);

    const above = o.rows.findIndex((r) => o.price !== null && r.strike >= o.price);
    const split = above === -1 ? o.rows.length : above;
    const rows = showAll ? o.rows : o.rows.slice(Math.max(split - NEAR_STRIKES, 0), split + NEAR_STRIKES);
    const cells = (s, order) => order.map((k) =>
      el("span", s && s.itm ? "itm" : "", s ? (k === "open_interest" ? fmtCompact(s[k]) : fmtOpt(s[k])) : ""));
    rows.forEach((r) => {
      if (o.price !== null && r === o.rows[split]) {
        list.append(el("li", "chain-price", o.symbol + " " + fmtMoney(o.price, o.currency)));
      }
      const li = el("li");
      li.append(...cells(r.call, ["open_interest", "bid", "ask"]), el("span", "strike", String(r.strike)),
                ...cells(r.put, ["bid", "ask", "open_interest"]));
      list.append(li);
    });
    if (o.price !== null && split === o.rows.length) {
      list.append(el("li", "chain-price", o.symbol + " " + fmtMoney(o.price, o.currency)));
    }
    return list;
  }

  async function renderOptions(body, seq, bar) {
    const symbol = state.symbol;
    const picked = optionExpiry && optionExpiry.symbol === symbol ? optionExpiry.expiry : null;
    body.replaceChildren(bar, el("p", "muted", "Loading…"));
    let o;
    try {
      o = await Api.options(symbol, picked);
    } catch (err) {
      if (stale(seq)) return;
      body.lastChild.textContent = err.status === 404
        ? "Yahoo lists options for US stocks and ETFs, and " + symbol + " has none."
        : "Options data unavailable right now.";
      return;
    }
    if (stale(seq)) return;
    body.replaceChildren(bar);

    const select = el("select");
    o.expiries.forEach((e) => {
      const opt = el("option", "", fmtExpiry(e));
      opt.value = e;
      opt.selected = e === o.expiry;
      select.append(opt);
    });
    select.addEventListener("change", () => {
      optionExpiry = { symbol, expiry: select.value };
      showTab("company");
    });
    const pick = el("label", "expiry-pick");
    pick.append(el("span", "chips-label", "Expiry"), select);
    body.append(pick);

    body.append(section("move", "Expected move"));
    if (o.expected_move) {
      const grid = el("div", "macro-grid");
      grid.append(expectedMoveTile(o));
      body.append(grid);
    } else {
      body.append(el("p", "muted", "Not enough quotes at the money to estimate it."));
    }

    body.append(section("chain", "Chain"));
    const ratios = [o.put_call_volume !== null && "Put/call volume " + o.put_call_volume.toFixed(2),
                    o.put_call_oi !== null && "open interest " + o.put_call_oi.toFixed(2)];
    if (ratios.some(Boolean)) body.append(el("div", "trade-summary num", ratios.filter(Boolean).join(" · ")));
    const showAll = load("options.all", false);
    const ALL = "All " + o.rows.length + " strikes";
    const filter = chipRow("Show", [ALL], showAll ? [ALL] : [], (sel) => {
      save("options.all", sel.length > 0);
      pendingSection = "chain";  // stay on the chain after the re-render
      showTab("company");
    });
    filter.classList.add("insider-filter");
    body.append(filter, chainTable(o, showAll),
                el("p", "source-note", "Source: Yahoo Finance, delayed about 15 minutes. The expected move is the price of " +
                                       "buying both the call and the put nearest the stock price: the move the options " +
                                       "market is pricing in by expiry, a rough guide rather than a forecast. Shaded cells " +
                                       "are in the money. OI = open interest (contracts outstanding)."));
    scrollToPending();
  }

  // ---- Company overview: who the company is, key ratios, a year of price, analysts and next earnings ----
  const fmtRatio = (v, digits = 1) => (v === null || v === undefined ? "–" : v.toFixed(digits));
  const fmtPctR = (v) => (v === null || v === undefined ? "–" : v.toFixed(1) + "%");
  const RATIO_GROUPS = [
    ["Valuation", [["Market cap", (r, c) => fmtMoney(r.market_cap, c, true)], ["P/E", (r) => fmtRatio(r.pe)],
                   ["Forward P/E", (r) => fmtRatio(r.forward_pe)], ["PEG", (r) => fmtRatio(r.peg, 2)],
                   ["Price/book", (r) => fmtRatio(r.pb)], ["Price/sales", (r) => fmtRatio(r.ps)],
                   ["EV/EBITDA", (r) => fmtRatio(r.ev_ebitda)]]],
    ["Profitability", [["Gross margin", (r) => fmtPctR(r.gross_margin)], ["Operating margin", (r) => fmtPctR(r.operating_margin)],
                       ["Profit margin", (r) => fmtPctR(r.profit_margin)], ["Return on equity", (r) => fmtPctR(r.roe)],
                       ["Revenue growth", (r) => fmtPctR(r.revenue_growth)], ["Earnings growth", (r) => fmtPctR(r.earnings_growth)]]],
    ["Balance sheet & risk", [["Cash", (r, c) => fmtMoney(r.cash, c, true)], ["Debt", (r, c) => fmtMoney(r.debt, c, true)],
                              ["Debt/equity", (r) => fmtRatio(r.debt_to_equity, 0) + (r.debt_to_equity === null ? "" : "%")],
                              ["Free cash flow (levered)", (r, c) => fmtMoney(r.free_cash_flow, c, true)], ["Beta", (r) => fmtRatio(r.beta, 2)],
                              ["Dividend yield", (r) => fmtPctR(r.div_yield)], ["Held by insiders", (r) => fmtPctR(r.insiders_pct)]]],
  ];

  function profileHead(p) {
    const box = el("div", "ov-head");
    const facts = [p.sector, p.industry, [p.city, p.country].filter(Boolean).join(", "),
                   p.employees ? p.employees.toLocaleString("en-US") + " employees" : ""].filter(Boolean).join(" · ");
    box.append(el("div", "ov-name", p.name || p.symbol), el("div", "muted ov-facts", facts));
    if (p.website) box.append(link(p.website, "ov-site", p.website.replace(/^https?:\/\/(www\.)?/, "")));
    if (p.summary) {
      const text = el("p", "ov-summary clamp", p.summary);
      const more = el("button", "chip", "More");
      more.type = "button";
      more.addEventListener("click", () => {
        text.classList.toggle("clamp");
        more.textContent = text.classList.contains("clamp") ? "More" : "Less";
      });
      box.append(text, more);
    }
    return box;
  }

  function priceTile(bars, currency) {
    const tile = el("article", "macro-tile");
    const points = bars.map((b) => ({ date: b.time, value: b.close }));
    const last = points[points.length - 1];
    const first = points[0];
    const change = (last.value - first.value) / first.value * 100;
    const value = el("div", "macro-value num", fmtMoney(last.value, currency));
    const sub = el("div", "macro-sub num " + dirClass(change), "1 year " + signedNum(change, 1) + "%");
    const spark = el("div", "spark");
    tile.append(el("div", "macro-title", "Price, last 12 months"), value, sub, spark);
    Sparkline.render(spark, points, (p) => {
      value.textContent = fmtMoney(p ? p.value : last.value, currency);
      sub.textContent = p ? fmtDay(p.date) : "1 year " + signedNum(change, 1) + "%";
    });
    const range = el("div", "spark-range");
    range.append(el("span", "", fmtDay(first.date)), el("span", "", fmtDay(last.date)));
    tile.append(range);
    return tile;
  }

  function ratioTable(r, currency) {
    const wrap = el("div", "ov-ratios");
    RATIO_GROUPS.forEach(([title, rows]) => {
      const dl = el("dl", "ov-ratio-group");
      dl.append(el("dt", "ov-ratio-title", title));
      rows.forEach(([label, fmt]) => {
        const row = el("div", "ov-ratio");
        row.append(el("dt", "", label), el("dd", "num", fmt(r, currency)));
        dl.append(row);
      });
      wrap.append(dl);
    });
    return wrap;
  }

  async function renderOverview(body, seq, bar) {
    const symbol = state.symbol;
    body.replaceChildren(bar, el("p", "muted", "Loading…"));
    const [prof, hist, anr, ern] = await Promise.allSettled([Api.profile(symbol), Api.history(symbol, "1Y"),
                                                             Api.analysts(symbol), Api.earnings(symbol)]);
    if (stale(seq)) return;
    if (prof.status === "rejected") {
      body.lastChild.textContent = prof.reason.status === 404
        ? "The overview covers company stocks, and " + symbol + " isn't one."
        : "Company overview unavailable right now.";
      return;
    }
    const p = prof.value;
    const currency = p.currency;
    body.replaceChildren(bar, profileHead(p));
    const grid = el("div", "macro-grid");
    if (hist.status === "fulfilled" && hist.value.length > 1) grid.append(priceTile(hist.value, currency));
    const e = ern.status === "fulfilled" ? ern.value : null;
    const next = e && e.next && e.next.date >= new Date().toLocaleDateString("en-CA") ? e.next : null;
    if (next) grid.append(nextEarningsTile(next, e.currency));
    if (grid.childElementCount) body.append(grid);

    body.append(section("ratios", "Key figures"), ratioTable(p.ratios, p.financial_currency || currency));

    const a = anr.status === "fulfilled" ? anr.value : null;
    if (a && ((a.targets && a.targets.mean !== null) || a.counts)) {
      body.append(section("targets", "What analysts say"));
      if (a.counts) {
        const consensus = a.consensus ? "Consensus " + a.consensus.replace("_", " ") : "";
        if (consensus) body.append(el("div", "trade-summary", consensus + (a.analysts ? " · " + a.analysts + " analysts" : "")));
        body.append(ratingBars(a.counts, a.prior_counts));
      }
      if (a.targets && a.targets.mean !== null) body.append(targetRange(a.targets, a.currency));
    }
    body.append(el("p", "source-note", "Yahoo Finance, delayed. Margins and growth are for the last 12 months; " +
                                       "the Earnings, Ownership and Financials views have the detail."));
  }

  // ---- Company tab: Overview · Financials · Earnings · Ownership · Options ----
  const COMPANY_VIEWS = [["overview", "Overview"], ["financials", "Financials"], ["earnings", "Earnings"],
                         ["ownership", "Ownership"], ["options", "Options"]];
  const COMPANY_RENDER = { overview: renderOverview, financials: renderFinancials, earnings: renderEarnings,
                           ownership: renderOwnership, options: renderOptions };

  function renderCompany(body, seq) {
    let view = load("company.view", "overview");
    if (!COMPANY_VIEWS.some(([key]) => key === view)) view = "overview";
    const bar = el("div", "tab-toolbar");
    bar.append(segmented(COMPANY_VIEWS, view, (v) => {
      save("company.view", v);
      showTab("company");
    }));
    if (COMPANY_RENDER[view]) COMPANY_RENDER[view](body, seq, bar);
    else body.replaceChildren(bar, el("p", "muted", "Coming soon."));
  }

  // ---- Start ----
  let started = false;
  PriceChart.create($("chart"), $("rsi"), renderLegend);
  PriceChart.setIndicators(state.indicators);
  applyTheme(load("theme", "auto"));
  if (!RANGES.includes(state.range)) state.range = "6M";
  renderRanges();
  renderIndicators();
  setLeftView(state.leftView);
  renderWatchlist();
  selectSymbol(state.symbol);
  showTab(currentTab);
  started = true;
  refreshQuotes();
  refreshSnapshot();
  offerGuide();

  setInterval(() => {
    // A background tab still checks prices when alerts are waiting; everything else waits for the tab to show.
    if (document.hidden) { if (activeAlerts().length) refreshQuotes(); return; }
    refreshQuotes();
    refreshSnapshot();
    refreshQuote();
  }, REFRESH_MS);
})();
