"""Configuration for the Clutch Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT           port the API listens on (default 8000)
    CLUTCH_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                   (default: none). No proxy needed: your own connection works.
                   Set one only if your connection gets blocked.

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

CLUTCH_PROXY = os.environ.get("CLUTCH_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CLUTCH_EXIT = CLUTCH_PROXY      # the exit every session leaves through: your proxy, or direct
CLUTCH_PORTFOLIO_MAX_ITEMS = 100
CLUTCH_SHOW_CERTIFICATION_DATES = False
MAX_RETRIES = 3
RETRY_BACKOFF = 2
