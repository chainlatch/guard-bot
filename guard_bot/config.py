"""Environment-driven configuration for Chainlatch Guard Bot."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _admin_ids(value: str | None) -> tuple[int, ...]:
    ids: list[int] = []
    for part in (value or "").replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            ids.append(int(part))
    return tuple(sorted(set(ids)))


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_ids: tuple[int, ...] = ()
    db_path: str = "guard_bot.sqlite3"
    captcha_timeout: int = 120
    max_strikes: int = 3
    strike_window_minutes: int = 60
    mute_minutes: int = 60
    warning_ttl: int = 8
    block_links: bool = True
    block_forwarded_channels: bool = False
    welcome_text: str = "👋 Welcome, {mention}!\n\nPlease read the rules: /rules\nEnjoy your stay."
    rules_text: str = (
        "📜 <b>Community rules</b>\n\n"
        "1. No spam, unsolicited links, or referral links.\n"
        "2. No impersonation of admins or team members. Admins will never DM you first.\n"
        "3. No FUD raids, shilling other projects, or harassment.\n"
        "4. English only in the main chat unless stated otherwise.\n"
        "5. Never share seed phrases or private keys. Nobody legitimate will ask for them.\n\n"
        "Breaking the rules may result in a warning, mute, or ban."
    )

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env
        token = (env.get("BOT_TOKEN") or "").strip()
        if not token:
            raise ValueError("BOT_TOKEN is missing. Put it in .env or the environment (never commit it).")
        return cls(
            bot_token=token,
            admin_ids=_admin_ids(env.get("ADMIN_IDS")),
            db_path=(env.get("DB_PATH") or "guard_bot.sqlite3").strip(),
            captcha_timeout=max(30, int(env.get("CAPTCHA_TIMEOUT") or 120)),
            max_strikes=max(1, int(env.get("MAX_STRIKES") or 3)),
            strike_window_minutes=max(1, int(env.get("STRIKE_WINDOW_MINUTES") or 60)),
            mute_minutes=max(1, int(env.get("MUTE_MINUTES") or 60)),
            warning_ttl=max(2, int(env.get("WARNING_TTL") or 8)),
            block_links=_bool(env.get("BLOCK_LINKS"), True),
            block_forwarded_channels=_bool(env.get("BLOCK_FORWARDED_CHANNELS"), False),
            welcome_text=env.get("WELCOME_TEXT") or cls.welcome_text,
            rules_text=env.get("RULES_TEXT") or cls.rules_text,
        )
