// Stock screener page (SCRN): filter US stocks over $2B by sector and valuation, sort by any column, click a row to
// chart it. Exposed as the `Screener` global. Filtering runs on the server against an hourly Yahoo snapshot.
// Persisted in localStorage: bba.screener ({sector, filters, sort, desc}) and bba.screens (saved screens by name).
var Screener = (function () {
  // key, label, how to show it, and `scale`: what one unit typed in a filter box means (market cap in $B).
  const FIELDS = [
    { key: "price", label: "Price", fmt: "price" },
    { key: "change_pct", label: "Day %", fmt: "pct", signed: true },
    { key: "market_cap", label: "Mkt cap", fmt: "compact", filterLabel: "Market cap ($B)", scale: 1e9 },
    { key: "pe", label: "P/E", fmt: "num" },
    { key: "forward_pe", label: "Fwd P/E", fmt: "num" },
    { key: "pb", label: "P/B", fmt: "num" },
    { key: "div_yield", label: "Div yld", fmt: "pct", filterLabel: "Dividend yield %" },
    { key: "change_52w_pct", label: "1Y %", fmt: "pct", signed: true, filterLabel: "1-year change %" },
    { key: "from_high_pct", label: "Off high", fmt: "pct", signed: true, filterLabel: "% from 52-week high" },
    { key: "vs_200d_pct", label: "vs 200d", fmt: "pct", signed: true, filterLabel: "% vs 200-day average" },
    { key: "avg_volume", label: "Avg vol", fmt: "compact", filterLabel: "Avg volume (millions)", scale: 1e6 },
    { key: "rating", label: "Rating", fmt: "num", filterLabel: "Analyst rating (1 buy … 5 sell)" },
  ];
  const BY_KEY = Object.fromEntries(FIELDS.map((f) => [f.key, f]));
  const PRESETS = {
    "Value": { filters: [["pe", "lt", 15], ["pe", "gt", 0], ["pb", "lt", 2], ["pb", "gt", 0]], sort: "pe", desc: false },
    "Dividends": { filters: [["div_yield", "gt", 3]], sort: "div_yield", desc: true },
    "Near 52w high": { filters: [["from_high_pct", "gt", -3]], sort: "change_52w_pct", desc: true },
    "Beaten down": { filters: [["from_high_pct", "lt", -40]], sort: "from_high_pct", desc: false },
    "Mega caps": { filters: [["market_cap", "gt", 200]], sort: "market_cap", desc: true },
    "Analyst favorites": { filters: [["rating", "lt", 1.8]], sort: "rating", desc: false },
  };
  const LIMIT = 200;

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
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function fmt(value, field) {
    if (value === null || value === undefined) return "–";
    if (field.fmt === "compact") return value.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 });
    if (field.fmt === "price") return value.toFixed(2);
    if (field.fmt === "pct") return (field.signed && value > 0 ? "+" : "") + value.toFixed(1) + "%";
    return value.toFixed(1);
  }

  let root = null;
  let onPick = null;
  let seq = 0;
  // filters are [field, op, value-as-typed]; scale is applied when sending.
  let state = { sector: "", filters: [], sort: "market_cap", desc: true, ...load("screener", {}) };

  function persist() {
    save("screener", state);
  }

  function query() {
    const filters = state.filters
      .filter(([k, , v]) => BY_KEY[k] && v !== "" && Number.isFinite(Number(v)))
      .map(([k, op, v]) => k + ":" + op + ":" + Number(v) * (BY_KEY[k].scale || 1)).join(";");
    return { filters, sector: state.sector, sort: state.sort, desc: state.desc, limit: LIMIT };
  }

  function filterRow(f, i) {
    const row = el("div", "screen-filter");
    const field = el("select");
    FIELDS.forEach((x) => {
      const o = el("option", "", x.filterLabel || x.label);
      o.value = x.key;
      o.selected = x.key === f[0];
      field.append(o);
    });
    const op = el("select");
    [["gt", "above"], ["lt", "below"]].forEach(([v, t]) => {
      const o = el("option", "", t);
      o.value = v;
      o.selected = v === f[1];
      op.append(o);
    });
    const value = el("input");
    Object.assign(value, { type: "number", step: "any", value: f[2], placeholder: "value" });
    value.setAttribute("aria-label", "Filter value");
    const remove = el("button", "toast-close", "×");
    remove.type = "button";
    remove.title = "Remove filter";
    field.addEventListener("change", () => { state.filters[i][0] = field.value; update(); });
    op.addEventListener("change", () => { state.filters[i][1] = op.value; update(); });
    let typing = null;
    value.addEventListener("input", () => {
      state.filters[i][2] = value.value;
      clearTimeout(typing);
      typing = setTimeout(update, 400);
    });
    remove.addEventListener("click", () => { state.filters.splice(i, 1); update(true); });
    row.append(field, op, value, remove);
    return row;
  }

  function renderControls(sectors) {
    const box = root.querySelector(".screen-controls");
    const sector = el("select");
    [["", "All sectors"], ...sectors.map((s) => [s, s])].forEach(([v, t]) => {
      const o = el("option", "", t);
      o.value = v;
      o.selected = v === state.sector;
      sector.append(o);
    });
    sector.setAttribute("aria-label", "Sector");
    sector.addEventListener("change", () => { state.sector = sector.value; update(); });

    const presets = el("div", "chips");
    presets.append(el("span", "chips-label", "Presets"));
    Object.entries(PRESETS).forEach(([name, p]) => {
      const b = el("button", "chip", name);
      b.type = "button";
      b.addEventListener("click", () => {
        state = { ...state, filters: p.filters.map((f) => [...f]), sort: p.sort, desc: p.desc };
        update(true);
      });
      presets.append(b);
    });

    const saved = load("screens", {});
    const mine = el("div", "chips");
    mine.append(el("span", "chips-label", "Saved"));
    Object.keys(saved).forEach((name) => {
      const b = el("button", "chip", name);
      b.type = "button";
      b.title = "Load this screen";
      b.addEventListener("click", () => { state = { ...state, ...saved[name] }; update(true); });
      const x = el("button", "chip chip-x", "×");
      x.type = "button";
      x.title = "Delete " + name;
      x.addEventListener("click", () => { delete saved[name]; save("screens", saved); renderControls(sectors); });
      mine.append(b, x);
    });
    const form = el("form", "screen-save");
    const name = el("input");
    Object.assign(name, { placeholder: "Name this screen", maxLength: 30 });
    name.setAttribute("aria-label", "Screen name");
    form.append(name, el("button", "btn", "Save"));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const n = name.value.trim();
      if (!n) return;
      saved[n] = { sector: state.sector, filters: state.filters, sort: state.sort, desc: state.desc };
      save("screens", saved);
      renderControls(sectors);
    });
    mine.append(form);

    const filters = el("div", "screen-filters");
    state.filters.forEach((f, i) => filters.append(filterRow(f, i)));
    const add = el("button", "btn", "+ Filter");
    add.type = "button";
    add.addEventListener("click", () => { state.filters.push(["pe", "lt", ""]); renderControls(sectors); });
    const clear = el("button", "btn", "Clear");
    clear.type = "button";
    clear.addEventListener("click", () => { state = { ...state, sector: "", filters: [] }; update(true); });
    const line = el("div", "screen-line");
    line.append(sector, add, clear);
    box.replaceChildren(line, filters, presets, mine);
  }

  function renderTable(data) {
    const cols = [{ key: "symbol", label: "Symbol" }, { key: "name", label: "Name" }, { key: "sector", label: "Sector" },
                  ...FIELDS];
    const table = el("table", "screen-table");
    const head = el("tr");
    cols.forEach((c) => {
      const th = el("th", BY_KEY[c.key] ? "num" : "");
      const b = el("button", "", c.label + (state.sort === c.key ? (state.desc ? " ↓" : " ↑") : ""));
      b.type = "button";
      b.title = "Sort by " + (c.filterLabel || c.label);
      b.addEventListener("click", () => {
        if (state.sort === c.key) state.desc = !state.desc;
        else { state.sort = c.key; state.desc = !["symbol", "name", "sector", "pe", "forward_pe", "pb", "rating"].includes(c.key); }
        update();
      });
      th.setAttribute("aria-sort", state.sort === c.key ? (state.desc ? "descending" : "ascending") : "none");
      th.append(b);
      head.append(th);
    });
    const thead = el("thead");
    thead.append(head);
    const tbody = el("tbody");
    data.rows.forEach((r) => {
      const tr = el("tr");
      tr.tabIndex = 0;
      tr.title = "Open " + r.symbol + " in the markets view";
      tr.append(el("td", "num sym", r.symbol), el("td", "name", r.name), el("td", "muted", r.sector));
      FIELDS.forEach((f) => {
        const v = r[f.key];
        const td = el("td", "num", fmt(v, f));
        if (f.signed && v) td.classList.add(v > 0 ? "up" : "down");
        tr.append(td);
      });
      const pick = () => onPick(r.symbol, r.name);
      tr.addEventListener("click", pick);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") pick(); });
      tbody.append(tr);
    });
    table.append(thead, tbody);
    const wrap = root.querySelector(".screen-results");
    wrap.replaceChildren(table);
    if (!data.rows.length) wrap.append(el("p", "hint", "No stocks match. Loosen a filter or pick another sector."));
  }

  function renderStatus(data, error) {
    const box = root.querySelector(".screen-status");
    if (error) { box.textContent = error; return; }
    if (!data) { box.textContent = "Loading about 2,000 US stocks from Yahoo Finance (up to 20 seconds the first time)…"; return; }
    const shown = data.matches > data.rows.length ? " (first " + data.rows.length + " shown)" : "";
    const when = new Date(data.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const a = el("a", "", data.source);
    a.href = data.url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    box.replaceChildren(data.matches.toLocaleString("en-US") + " of " + data.universe.toLocaleString("en-US") +
      " US stocks over $2B on NYSE and Nasdaq" + shown + " · data from ", a, ", delayed, as of " + when +
      (data.failed.length ? " · " + data.failed.join(", ") + " didn't load" : ""));
  }

  let sectors = [];
  async function update(redrawControls) {
    persist();
    if (redrawControls) renderControls(sectors);
    const mine = ++seq;
    if (!root.querySelector(".screen-table")) renderStatus(null);
    try {
      const data = await Api.screener(query());
      if (mine !== seq) return;
      if (!sectors.length) { sectors = data.sectors; renderControls(sectors); }
      renderStatus(data);
      renderTable(data);
    } catch (err) {
      if (mine !== seq) return;
      renderStatus(null, "Couldn't load the screener (" + err.message + ").");
    }
  }

  return {
    // container: the page element; pick(symbol, name): open a stock in the markets view.
    open(container, pick) {
      onPick = pick;
      if (!root) {
        root = container;
        const head = el("div", "screen-head");
        head.append(el("h2", "", "Stock screener"), el("p", "screen-status muted"));
        root.append(head, el("div", "screen-controls"), el("div", "screen-results"));
        renderControls([]);
      }
      update();
    },
  };
})();
