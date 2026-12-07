"""Settings loaded from .env (see .env.example). Never commit real keys."""

import os

from dotenv import load_dotenv

load_dotenv()

FRED_API_KEY = os.getenv("FRED_API_KEY", "")
AISSTREAM_API_KEY = os.getenv("AISSTREAM_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
# SEC requires a descriptive User-Agent with a contact email, e.g. "Market Terminal you@example.com".
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")
CACHE_PATH = os.getenv("CACHE_PATH", "cache.sqlite3")
# Host names the server answers to (comma-separated). Others are refused, which blocks DNS rebinding from a web page.
ALLOWED_HOSTS = [h.strip().lower() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",") if h.strip()]
