from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from guard_bot.config import Settings  # noqa: E402
from guard_bot.db import Database  # noqa: E402
from guard_bot.logic import contains_link, display_name, format_minutes, mention_html, parse_minutes  # noqa: E402


@pytest.fixture()
def db():
    database = Database(":memory:")
    yield database
    database.close()


def test_settings_from_env_defaults_and_parsing():
    s = Settings.from_env({"BOT_TOKEN": "123:abc", "ADMIN_IDS": "10, 20;30", "BLOCK_LINKS": "false", "CAPTCHA_TIMEOUT": "5"})
    assert s.bot_token == "123:abc"
    assert s.admin_ids == (10, 20, 30)
    assert s.block_links is False
    assert s.captcha_timeout == 30  # clamped to a safe minimum
    assert s.max_strikes == 3
    with pytest.raises(ValueError):
        Settings.from_env({})


def test_contains_link_detects_common_link_shapes():
    assert contains_link("check https://example.com/airdrop")
    assert contains_link("join t.me/spam_channel now")
    assert contains_link("visit www.example.org")
    assert contains_link("claim at dubious.xyz")
    assert contains_link("CA: 0x1234 more at pump.fun")  # .fun is intentionally blocked too
    assert contains_link("The file is config.yaml and fee is 0.5%") is False
    assert not contains_link("gm everyone, how are you?")
    assert not contains_link("The file is config.yaml and fee is 0.5%")
    assert not contains_link("")
    assert not contains_link(None)


def test_display_name_and_mentions_escape_html():
    assert display_name("Alice", "", "alice") == "Alice"
    assert display_name("", "", "alice") == "@alice"
    assert display_name(None, None, None) == "there"
    m = mention_html(42, '<script>"x"</script>')
    assert m == '<a href="tg://user?id=42">&lt;script&gt;"x"&lt;/script&gt;</a>'


def test_parse_minutes_and_format():
    assert parse_minutes(None, 60) == 60
    assert parse_minutes("15", 60) == 15
    assert parse_minutes("abc", 60) == 60
    assert parse_minutes("999999", 60) == 10_080
    assert parse_minutes("0", 60) == 1
    assert format_minutes(45) == "45 min"
    assert format_minutes(120) == "2 h"
    assert format_minutes(90) == "1 h 30 min"


def test_captcha_lifecycle(db):
    token = db.create_captcha(chat_id=-100, user_id=7, ttl_seconds=120, now=1000)
    assert token and len(token) <= 16
    # duplicate active captcha is not created
    assert db.create_captcha(chat_id=-100, user_id=7, ttl_seconds=120, now=1001) is None
    # wrong user cannot solve
    assert db.solve_captcha(token, user_id=8, now=1002) is False
    # expired token cannot be solved
    assert db.solve_captcha(token, user_id=7, now=1121) is False
    # valid solve succeeds exactly once
    assert db.solve_captcha(token, user_id=7, now=1100) is True
    assert db.solve_captcha(token, user_id=7, now=1101) is False
    row = db.get_captcha(token)
    assert row["solved_at"] == 1100


def test_expired_captcha_allows_new_one_and_clear_removes_pending(db):
    old = db.create_captcha(1, 2, 60, now=100)
    assert old is not None
    new = db.create_captcha(1, 2, 60, now=200)
    assert new is not None and new != old
    db.clear_user_captchas(1, 2)
    assert db.get_captcha(new) is None


def test_strikes_window_and_reset(db):
    window = 3600
    assert db.add_strike(1, 2, window, now=100) == 1
    assert db.add_strike(1, 2, window, now=200) == 2
    assert db.add_strike(1, 2, window, now=300) == 3
    # first strike falls out of the 1h window
    assert db.add_strike(1, 2, window, now=3800) == 3
    assert db.active_strikes(1, 2, window, now=3800) == 3
    assert db.active_strikes(1, 2, window, now=8000) == 0
    db.reset_strikes(1, 2)
    assert db.add_strike(1, 2, window, now=8000) == 1
    # strikes are scoped per chat/user
    assert db.add_strike(2, 2, window, now=8000) == 1


def test_stats(db):
    db.create_captcha(5, 1, 60, now=1000)
    t2 = db.create_captcha(5, 2, 60, now=1000)
    db.solve_captcha(t2, 2, now=1010)
    db.add_strike(5, 1, 3600, now=1020)
    st = db.stats(5, 3600, now=1030)
    assert st == {"active_warnings": 1, "captchas_solved": 1, "captchas_pending": 1}
