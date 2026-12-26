"""Message templates for Chainlatch Guard Bot."""
from __future__ import annotations

CAPTCHA = (
    "🛡 {mention}, quick check before you can chat.\n\n"
    "Tap <b>I'm human</b> within {minutes} min to confirm you're a real person."
)

CAPTCHA_SOLVED = "✅ {mention} verified. Welcome to the community!"

CAPTCHA_TIMED_OUT = "⌛ Verification timed out for {mention}. An admin can restore access with /unmute."

CAPTCHA_ALREADY = "You're already verified ✅"

CAPTCHA_WRONG_USER = "This verification button is for another member."

CAPTCHA_EXPIRED = "This verification has expired. Ask an admin to /unmute you."

WARNING = "⚠️ {mention}, links are not allowed here. Warning {strikes}/{max_strikes}."

WARNING_MUTED = "⚠️ {mention}, links are not allowed here. You've been muted for {duration}. Warning {strikes}/{max_strikes}."

COMMAND_ADMIN_ONLY = "Admins only."

HELP_ADMIN = (
    "<b>Admin commands</b>\n"
    "/stats — captcha and warning stats\n"
    "/warn (reply) — add a warning\n"
    "/mute (reply) [minutes] — mute a member\n"
    "/unmute (reply) — restore a member's permissions\n"
    "/ban (reply) — remove a member\n"
    "/rules — post the community rules"
)

HELP_MEMBER = "New members verify with a button. Questions? Ask an admin."
