// Portfolio analytics page (RISK): a year of the current holdings "as if held", in one currency. Exposed as the
// `Analytics` global. Data from /api/portfolio/analytics; the holdings and base currency come from app.js.
var Analytics = (function () {
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  const signed = (v, d = 1) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
  const dir = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");
  function money(v, cur) {
    return v.toLocaleString("en-US", { style: "currency", currency: cur, maximumFractionDigits: 0 });
  }
  function fmtDay(iso) {
    return new Date(iso + "T00:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "2-digit" });
  }

  let root = null;
  let seq = 0;

  // Each figure: label, value, a plain-language note so a beginner can read it.
  function stats(d) {
    const m = d.metrics;
    const items = [
      ["Return, 1 year", signed(m.period_return_pct) + "%", dir(m.period_return_pct),
       "What today's holdings would have made over the last " + m.days + " trading days."],
      ["Volatility", m.volatility_pct.toFixed(1) + "%", "",
       "How much the value swings in a typical year. Stocks overall: about 15–20%."],
      ["Sharpe ratio", m.sharpe === null ? "–" : m.sharpe.toFixed(2), "",
       "Return above cash (" + m.risk_free_pct.toFixed(1) + "% T-bills) per unit of swing. Above 1 is good."],
      ["Worst fall", signed(m.max_drawdown_pct) + "%", dir(m.max_drawdown_pct),
       "The biggest drop from a high point to a later low during the year."],
      ["Value at risk (95%)", money(m.var95_value, d.base), "",
       "On 1 day in 20 you could lose about this much or more (" + m.var95_pct.toFixed(1) + "%)."],
      ["Beta vs S&P 500", m.beta === null ? "–" : m.beta.toFixed(2), "",
       "1 moves with the market; above 1 moves more, below 1 less. Correlation " +
       (m.correlation === null ? "–" : m.correlation.toFixed(2)) + "."],
    ];
    const grid = el("div", "macro-grid an-grid");
    items.forEach(([label, value, cls, note]) => {
      const tile = el("article", "macro-tile");
      tile.append(el("div", "macro-title", label), el("div", "macro-value num " + cls, value), el("p", "an-note", note));
      grid.append(tile);
    });
    return grid;
  }

  function valueTile(d) {
    const tile = el("article", "macro-tile an-value");
    const value = el("div", "macro-value num", money(d.value, d.base));
    const sub = el("div", "macro-sub num", "Value in " + d.base + " today");
    const spark = el("div", "spark");
    tile.append(el("div", "macro-title", "Portfolio value, as if held for a year"), value, sub, spark);
    Sparkline.render(spark, d.series, (p) => {
      value.textContent = money(p ? p.value : d.value, d.base);
      sub.textContent = p ? fmtDay(p.date) : "Value in " + d.base + " today";
    });
    const range = el("div", "spark-range");
    range.append(el("span", "", fmtDay(d.start)), el("span", "", fmtDay(d.end)));
    tile.append(range);
    return tile;
  }

  // Horizontal bars, one accent color, the share written beside each bar.
  function sectorBars(sectors) {
    const box = el("div", "an-bars");
    sectors.forEach((s) => {
      const row = el("div", "an-bar-row");
      row.title = s.name + ": " + s.weight_pct.toFixed(1) + "% of the portfolio";
      const track = el("div", "an-bar-track");
      const bar = el("div", "an-bar");
      bar.style.width = Math.max(0.5, s.weight_pct).toFixed(1) + "%";
      track.append(bar);
      row.append(el("span", "an-bar-label", s.name), track, el("span", "num an-bar-value", s.weight_pct.toFixed(1) + "%"));
      box.append(row);
    });
    return box;
  }

  function holdingsTable(d, onPick) {
    const table = el("table", "screen-table");
    const head = el("tr");
    [["Symbol", ""], ["Sector", ""], ["Value (" + d.base + ")", "num"], ["Weight", "num"], ["1-year return", "num"],
     ["Added to return", "num"]].forEach(([t, cls]) => {
      const th = el("th", cls);
      th.append(el("span", "an-th", t));
      head.append(th);
    });
    const thead = el("thead");
    thead.append(head);
    const tbody = el("tbody");
    d.holdings.forEach((h) => {
      const tr = el("tr");
      tr.tabIndex = 0;
      tr.append(el("td", "num sym", h.symbol), el("td", "muted", h.sector),
                el("td", "num", money(h.value, d.base)), el("td", "num", h.weight_pct.toFixed(1) + "%"),
                el("td", "num " + dir(h.return_pct), signed(h.return_pct) + "%"),
                el("td", "num " + dir(h.contribution_pct), signed(h.contribution_pct) + " pts"));
      tr.addEventListener("click", () => onPick(h.symbol));
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") onPick(h.symbol); });
      tbody.append(tr);
    });
    table.append(thead, tbody);
    return table;
  }

  async function load(holdings, base, onPick) {
    const mine = ++seq;
    const body = root.querySelector(".an-body");
    const status = root.querySelector(".screen-status");
    if (!holdings.length) {
      status.textContent = "";
      body.replaceChildren(el("p", "hint", "Add holdings in the Portfolio view (left panel) to analyse them here."));
      return;
    }
    status.textContent = "Loading a year of prices…";
    try {
      const d = await Api.portfolioAnalytics(holdings, base);
      if (mine !== seq) return;
      status.textContent = "Today's holdings as if held from " + fmtDay(d.start) + " to " + fmtDay(d.end) +
        ", in " + d.base + " · Yahoo Finance, delayed" +
        (d.missing.length ? " · left out (no price history): " + d.missing.join(", ") : "");
      const top = el("div", "macro-grid an-top");
      top.append(valueTile(d));
      const alloc = el("article", "macro-tile");
      alloc.append(el("div", "macro-title", "Allocation by sector"), sectorBars(d.sectors));
      top.append(alloc);
      body.replaceChildren(top, stats(d), el("h3", "fund-section", "Holdings"), holdingsTable(d, onPick),
        el("p", "source-note", "“Added to return” is how many percentage points each holding added to (or took " +
                               "from) the portfolio's 1-year return. Past swings don't predict future ones."));
    } catch (err) {
      if (mine !== seq) return;
      status.textContent = "";
      body.replaceChildren(el("p", "hint", "Couldn't analyse the portfolio (" + err.message + ")."));
    }
  }

  return {
    // holdings: [{symbol, shares}]; base: currency code; pick(symbol): open a stock in the markets view.
    open(container, holdings, base, pick) {
      if (!root) {
        root = container;
        const head = el("div", "screen-head");
        head.append(el("h2", "", "Portfolio analytics"), el("p", "screen-status muted"));
        root.append(head, el("div", "an-body"));
      }
      load(holdings, base, pick);
    },
  };
})();
