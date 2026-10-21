"""AI research via the Claude API (Phase 4).

Only runs when the user clicks a button, and results are cached forever by item id.
Consult the claude-api skill when implementing (model id, structured output).
"""

NEWS_NOTE_SECTIONS = ["what_happened", "why_it_matters", "what_to_watch", "sources"]
FILING_SUMMARY_SECTIONS = ["what_happened", "revenue", "guidance", "risks", "sentiment", "sources"]


def research_note(articles: list[dict]) -> dict:
    """News -> {what_happened, why_it_matters, what_to_watch, sources}."""
    raise NotImplementedError


def summarize_filing(symbol: str, filing_text: str, filing_url: str) -> dict:
    """Filing/earnings -> {what_happened, revenue, guidance, risks,
    sentiment: {label: positive|neutral|negative, reason}, sources}."""
    raise NotImplementedError
