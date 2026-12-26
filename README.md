# Chainlatch Guard Bot

A Telegram community guard for crypto groups: button captcha for new members, automatic link filtering, warnings with auto-mute, and admin tools. Built with aiogram 3 and SQLite.

**Live demo:** [@ChainlatchGuardDemoBot](https://t.me/ChainlatchGuardDemoBot) — type `/help` or `/rules`.  
**Interactive preview:** `site/demos/guard-bot-simulator.html`.

## Features

- **Button captcha** — new members are muted on join and must tap “I'm human” within `CAPTCHA_TIMEOUT` seconds. Solved captchas are one-time use, user-bound and expiry-checked.
- **Anti-link filter** — deletes messages/captions from non-admins containing URLs, `t.me/...`, or common domains (`.xyz`, `.fun`, `.io`, `.com`, `.me`, etc.). Optional filtering of forwarded channel posts.
- **3-strike system** — each violation inside a sliding 60-minute window adds a warning; at strike 3 the member is muted for `MUTE_MINUTES` minutes. Warnings auto-delete after `WARNING_TTL` seconds.
- **Admin commands** — `/stats`, `/warn`, `/mute`, `/unmute`, `/ban`, `/rules`, `/help`.
- **No external services** — SQLite storage, no API keys other than the bot token.

## Commands

| Command | Who | What |
|---|---|---|
| `/start` | anyone (private) | About the bot |
| `/rules` | anyone | Post the community rules |
| `/help` | anyone | Admin commands for admins, short hint for members |
| `/stats` | admins | Active warnings, captchas solved/pending |
| `/warn` (reply) | admins | Add a warning; auto-mutes at `MAX_STRIKES` |
| `/mute` (reply) `[minutes]` | admins | Mute a member (default `MUTE_MINUTES`) |
| `/unmute` (reply) | admins | Restore permissions and remove a pending captcha |
| `/ban` (reply) | admins | Remove a member |

## Setup

1. Create a bot in [@BotFather](https://t.me/BotFather), copy the token.
2. Copy `.env.example` to `.env` and fill in `BOT_TOKEN` and `ADMIN_IDS` (your numeric Telegram id).
3. Install dependencies and run:

```powershell
python -m pip install -r requirements.txt
python bot.py
```

4. Add the bot to your group, grant **Delete messages** and **Ban users** admin rights, then type `/help` in the group.
5. Optional: disable privacy mode in @BotFather (`/setprivacy` → Disable) so the bot can see all group messages for the link filter.

## Environment variables

See `.env.example`. Key options: `CAPTCHA_TIMEOUT` (default 120), `MAX_STRIKES` (3), `STRIKE_WINDOW_MINUTES` (60), `MUTE_MINUTES` (60), `BLOCK_LINKS` (true), `BLOCK_FORWARDED_CHANNELS` (false), `WARNING_TTL` (8).

## Tests

```powershell
python -m pytest -q
```

Tests cover captcha lifecycle/expiry/wrong-user protection, strike windows, stats, link detection, HTML escaping and config parsing.

## Production notes

- **Permissions:** the bot must be an admin with *Delete messages* and *Ban users* to enforce captcha/link deletion. Without them it logs warnings and degrades gracefully.
- **Hosting:** run on a small VPS (client-owned) with systemd or Docker; keep `.env` out of git.
- **Customisation for clients:** welcome text, rules, thresholds and mute durations are environment-driven. New features (wallet blacklists, force-join checks, multi-language texts) are quoted separately.
- **Security:** no seed phrases, private keys or wallet access; the bot only uses Telegram's Bot API.
