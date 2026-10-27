"""Settings loaded from .env (see .env.example). Never commit real keys."""

import os

from dotenv import load_dotenv

load_dotenv()

FRED_API_KEY = os.getenv("FRED_API_KEY", "")
AISSTREAM_API_KEY = os.getenv("AISSTREAM_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
# SEC requires a descriptive User-Agent with a contact email, e.g. "Bloomberg Alike you@example.com".
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")
CACHE_PATH = os.getenv("CACHE_PATH", "cache.sqlite3")
