// UI wiring: search, watchlist, chart ranges, side tabs, theme/fonts.
// Persisted settings live in localStorage under `bba.*` (e.g. bba.watchlist, bba.theme).
(function () {
  Api.health()
    .then(() => console.log("Backend OK"))
    .catch((err) => console.error("Backend unreachable:", err));

  // TODO Phase 1: search + watchlist + quote header + chart ranges
  // TODO Phase 2: News / Calendar / Macro tabs
  // TODO Phase 3: Fundamentals tab
  // TODO Phase 4: Research tab (generate on click, show "AI-generated, check sources")
})();
