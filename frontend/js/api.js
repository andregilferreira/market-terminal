// Thin fetch wrappers around the backend /api/* routes. Exposed as the `Api` global.
var Api = (function () {
  async function get(path) {
    const res = await fetch(path);
    if (!res.ok) throw new Error(path + " -> HTTP " + res.status);
    return res.json();
  }

  return {
    health: () => get("/api/health"),
    // TODO Phase 1: quote(symbol), history(symbol, range), search(q), snapshot()
    // TODO Phase 2: news(symbol?), calendar(filters), macro(seriesId)
    // TODO Phase 3: fundamentals(symbol), filings(symbol)
    // TODO Phase 4: researchNews(articles), researchFiling(symbol, url)
  };
})();
