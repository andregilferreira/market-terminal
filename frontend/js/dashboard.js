// Tile boards: DASH (world markets), FX (currencies + a cross-rate table) and CRYPTO. Each tile shows today's move
// and a one-month sparkline; click it to chart that symbol. Exposed as the `Dashboard` global:
// Dashboard.create(board, title, blurb) returns a page with open(container, pick) and close().
var Dashboard = (function () {
  const REFRESH_MS = 5 * 60 * 1000;  // the server caches each board for 5 minutes

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function fmtPrice(v) {
    if (v === null || v === undefined) return "–";
    const a = Math.abs(v);
    const digits = a >= 1000 ? 0 : a >= 10 ? 2 : a >= 0.1 ? 4 : 6;
    return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function fmtPct(v) {
    return v === null || v === undefined ? "–" : (v > 0 ? "+" : "") + v.toFixed(2) + "%";
  }
  const dir = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");

  function tile(t, onPick) {
    const box = el("button", "dash-tile");
    box.type = "button";
    box.title = "Open " + t.name + " (" + t.symbol + ") in the markets view";
    const head = el("div", "dash-tile-head");
    head.append(el("span", "dash-name", t.name), el("span", "dash-sym num muted", t.symbol));
    const line = el("div", "dash-line");
    const price = el("span", "dash-price num", fmtPrice(t.price));
    line.append(price, el("span", "num " + dir(t.change_pct), fmtPct(t.change_pct)));
    const spark = el("div", "spark dash-spark");
    const monthText = t.month_pct === null ? "" : "1M " + fmtPct(t.month_pct);
    const foot = el("div", "dash-foot num muted", monthText);
    box.append(head, line, spark, foot);
    box.addEventListener("click", () => onPick(t.symbol, t.name));
    // Hovering the sparkline shows that day's close in place of the latest price.
    requestAnimationFrame(() => Sparkline.render(spark, t.closes, (p) => {
      price.textContent = p ? fmtPrice(p.value) : fmtPrice(t.price);
      foot.textContent = p ? p.date : monthText;
    }));
    return box;
  }

  // Cross rates: how many units of the column currency one unit of the row currency buys.
  function matrixTable(m) {
    const table = el("table", "screen-table fx-matrix");
    const head = el("tr");
    head.append(el("th", "", ""));
    m.currencies.forEach((c) => head.append(el("th", "num", c)));
    const thead = el("thead");
    thead.append(head);
    const tbody = el("tbody");
    m.rows.forEach((row, i) => {
      const tr = el("tr");
      tr.append(el("td", "sym", "1 " + m.currencies[i]));
      row.forEach((v, j) => {
        const td = el("td", "num" + (i === j ? " muted" : ""), i === j ? "–" : fmtPrice(v));
        td.title = "1 " + m.currencies[i] + " = " + fmtPrice(v) + " " + m.currencies[j];
        tr.append(td);
      });
      tbody.append(tr);
    });
    table.append(thead, tbody);
    return table;
  }

  function create(board, title, blurb) {
    let root = null;
    let onPick = null;
    let timer = null;
    let seq = 0;

    async function load() {
      const mine = ++seq;
      const status = root.querySelector(".screen-status");
      try {
        const data = await Api.dashboard(board);
        if (mine !== seq) return;
        const parts = [];
        if (data.matrix) {
          const sec = el("section", "dash-group");
          sec.append(el("h3", "fund-section", "Cross rates"), matrixTable(data.matrix));
          parts.push(sec);
        }
        data.groups.forEach((g) => {
          const sec = el("section", "dash-group");
          const grid = el("div", "dash-grid");
          g.tiles.forEach((t) => grid.append(tile(t, onPick)));
          sec.append(el("h3", "fund-section", g.title), grid);
          parts.push(sec);
        });
        root.querySelector(".dash-body").replaceChildren(...parts);
        const when = new Date(data.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        status.textContent = blurb + " · Yahoo Finance, delayed · as of " + when + " · click a tile to chart it";
      } catch (err) {
        if (mine !== seq) return;
        status.textContent = "Couldn't load this page (" + err.message + "). Retrying in 5 minutes.";
      }
    }

    return {
      open(container, pick) {
        onPick = pick;
        if (!root) {
          root = container;
          const head = el("div", "screen-head");
          head.append(el("h2", "", title), el("p", "screen-status muted", "Loading…"));
          root.append(head, el("div", "dash-body"));
        }
        load();
        clearInterval(timer);
        timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
      },
      close() {
        clearInterval(timer);
        timer = null;
      },
    };
  }

  return { create };
})();
