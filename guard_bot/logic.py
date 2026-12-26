"""Pure helper functions for Chainlatch Guard Bot (easy to unit-test)."""
from __future__ import annotations

import html
import re

# Matches http(s) URLs, www. hosts, Telegram links and common crypto-adjacent TLDs.
LINK_RE = re.compile(
    r"(?i)(?:https?://\S+|www\.\S+|(?:t\.me|telegram\.me|telegram\.dog)/\S+|\b[a-z0-9][a-z0-9-]{1,62}\.(?:com|net|org|io|xyz|app|gg|me|tv|co|ly|to|so|dev|ai|fi|pro|finance|exchange|trade|market|money|capital|ventures|click|site|online|store|fun|icu|top|info|biz|link|club|world|life|space|website|shop|art|tech|digital)\b)"
)


def contains_link(text: str | None) -> bool:
    """Return True if the message text/caption contains a link-like token."""
    return bool(text and LINK_RE.search(text))


def display_name(first_name: str | None, last_name: str | None = None, username: str | None = None, fallback: str = "there") -> str:
    """Return a plain-text display name."""
    full = " ".join(p for p in [(first_name or "").strip(), (last_name or "").strip()] if p).strip()
    return full or ((username or "").strip() and "@" + username.strip()) or fallback


def mention_html(user_id: int, name: str) -> str:
    """HTML mention that works even if the user has no public username."""
    return f'<a href="tg://user?id={int(user_id)}">{html.escape(name, quote=False)}</a>'


def format_minutes(minutes: int) -> str:
    minutes = int(minutes)
    if minutes < 60:
        return f"{minutes} min"
    hours, mins = divmod(minutes, 60)
    if mins == 0:
        return f"{hours} h"
    return f"{hours} h {mins} min"


def parse_minutes(args: str | None, default: int, minimum: int = 1, maximum: int = 10_080) -> int:
    """Parse an integer number of minutes from a command argument, clamped to [minimum, maximum]."""
    raw = (args or "").strip().split(" ")[0] if (args or "").strip() else ""
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))
