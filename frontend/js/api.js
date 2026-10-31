// Thin fetch wrappers around the backend /api/* routes. Exposed as the `Api` global.
var Api = (function () {
  async function get(path) {
    const res = await fetch(path);
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      const err = new Error(body.detail || path + " -> HTTP " + res.status);
      err.status = res.status;
      err.body = body;
      throw err;
    }
    return res.json();
  }

  const enc = encodeURIComponent;

  return {
    health: () => get("/api/health"),
    quote: (symbol) => get("/api/quote/" + enc(symbol)),
    quotes: (symbols) => get("/api/quotes?symbols=" + enc(symbols.join(","))),
    history: (symbol, range) => get("/api/history/" + enc(symbol) + "?range=" + enc(range)),
    search: (q) => get("/api/search?q=" + enc(q)),
    snapshot: () => get("/api/snapshot"),
    dashboard: (board) => get("/api/dashboard?board=" + enc(board || "dash")),
    news: (symbol) => get(symbol ? "/api/news/" + enc(symbol) : "/api/news"),
    calendar: () => get("/api/calendar"),
    macroList: () => get("/api/macro"),
    yieldCurve: () => get("/api/yieldcurve"),
    macro: (seriesId) => get("/api/macro/" + enc(seriesId)),
    fundamentals: (symbol) => get("/api/fundamentals/" + enc(symbol)),
    filings: (symbol) => get("/api/filings/" + enc(symbol)),
    insiders: (symbol) => get("/api/insiders/" + enc(symbol)),
    earnings: (symbol) => get("/api/earnings/" + enc(symbol)),
    profile: (symbol) => get("/api/profile/" + enc(symbol)),
    analysts: (symbol) => get("/api/analysts/" + enc(symbol)),
    holders: (symbol) => get("/api/holders/" + enc(symbol)),
    options: (symbol, expiry) => get("/api/options/" + enc(symbol) + (expiry ? "?expiry=" + enc(expiry) : "")),
    flights: (bbox) => get("/api/flights?bbox=" + enc(bbox)),
    ships: (bbox) => get("/api/ships?bbox=" + enc(bbox)),
    trains: (bbox) => get("/api/trains?bbox=" + enc(bbox)),
    portfolioFx: (symbols, base) => get("/api/portfolio/fx?symbols=" + enc(symbols.join(",")) + "&base=" + enc(base)),
    portfolioAnalytics: (holdings, base) => get("/api/portfolio/analytics?holdings=" +
      enc(holdings.map((h) => h.symbol + ":" + h.shares).join(",")) + "&base=" + enc(base)),
    metrics: (symbols) => get("/api/metrics?symbols=" + enc(symbols.join(","))),
    screener: (q) => get("/api/screener?" + new URLSearchParams(q).toString()),
    trail: (kind, id) => get("/api/trail?kind=" + enc(kind) + "&id=" + enc(id)),
    trails: (kind, bbox, minutes) => get("/api/trails?kind=" + enc(kind) + "&bbox=" + enc(bbox) + "&minutes=" + enc(minutes)),
    // TODO Phase 4: researchNews(articles), researchFiling(symbol, url)
  };
})();
