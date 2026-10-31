// Market dashboard page (DASH): world indices, rates, US sectors, currencies, commodities and crypto on one screen,
// each tile with today's move and a one-month sparkline. Exposed as the `Dashboard` global. Click a tile to chart it.
var Dashboard = (function () {
  const REFRESH_MS = 5 * 60 * 1000;  // the server caches the dashboard for 5 minutes

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function fmtPrice(v) {
    if (v === null || v === undefined) return "–";
    const digits = Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 10 ? 2 : 4;
    return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function fmtPct(v) {
    return v === null || v === undefined ? "–" : (v > 0 ? "+" : "") + v.toFixed(2) + "%";
  }
  const dir = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");

  let root = null;
  let onPick = null;
  let timer = null;
  let seq = 0;

  function tile(t) {
    const box = el("button", "dash-tile");
    box.type = "button";
    box.title = "Open " + t.name + " (" + t.symbol + ") in the markets view";
    const head = el("div", "dash-tile-head");
    head.append(el("span", "dash-name", t.name), el("span", "dash-sym num muted", t.symbol));
    const line = el("div", "dash-line");
    const price = el("span", "dash-price num", fmtPrice(t.price));
    line.append(price, el("span", "num " + dir(t.change_pct), fmtPct(t.change_pct)));
    const spark = el("div", "spark dash-spark");
    const foot = el("div", "dash-foot num muted", t.month_pct === null ? "" : "1M " + fmtPct(t.month_pct));
    box.append(head, line, spark, foot);
    box.addEventListener("click", () => onPick(t.symbol, t.name));
    // Hovering the sparkline shows that day's close in place of the latest price.
    requestAnimationFrame(() => Sparkline.render(spark, t.closes, (p) => {
      price.textContent = p ? fmtPrice(p.value) : fmtPrice(t.price);
      foot.textContent = p ? p.date : t.month_pct === null ? "" : "1M " + fmtPct(t.month_pct);
    }));
    return box;
  }

  async function load() {
    const mine = ++seq;
    const status = root.querySelector(".screen-status");
    try {
      const data = await Api.dashboard();
      if (mine !== seq) return;
      const body = root.querySelector(".dash-body");
      body.replaceChildren(...data.groups.map((g) => {
        const sec = el("section", "dash-group");
        const grid = el("div", "dash-grid");
        g.tiles.forEach((t) => grid.append(tile(t)));
        sec.append(el("h3", "fund-section", g.title), grid);
        return sec;
      }));
      const when = new Date(data.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      status.textContent = "Today's move and the last month · Yahoo Finance, delayed · as of " + when +
        " · click a tile to chart it";
    } catch (err) {
      if (mine !== seq) return;
      status.textContent = "Couldn't load the dashboard (" + err.message + "). Retrying in 5 minutes.";
    }
  }

  return {
    open(container, pick) {
      onPick = pick;
      if (!root) {
        root = container;
        const head = el("div", "screen-head");
        head.append(el("h2", "", "Market dashboard"), el("p", "screen-status muted", "Loading…"));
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
})();
