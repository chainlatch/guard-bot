"""Chainlatch Guard Bot — Telegram community guard with button captcha, link filtering and admin tools.

Run:
    cp .env.example .env   # add BOT_TOKEN and ADMIN_IDS
    python bot.py

The bot must be an administrator in the group with "Delete messages" and "Ban users" rights.
"""
from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart, ChatMemberUpdatedFilter, IS_NOT_MEMBER, MEMBER
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    ChatMemberUpdated,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)

from guard_bot import texts
from guard_bot.config import Settings
from guard_bot.db import Database
from guard_bot.logic import contains_link, display_name, format_minutes, mention_html, parse_minutes

logger = logging.getLogger("chainlatch.guard_bot")

READ_ONLY = ChatPermissions()
RESTORED = ChatPermissions(
    can_send_messages=True,
    can_send_audios=True,
    can_send_documents=True,
    can_send_photos=True,
    can_send_videos=True,
    can_send_video_notes=True,
    can_send_voice_notes=True,
    can_send_polls=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
    can_react_to_messages=True,
)


class AdminCache:
    """Small in-memory admin cache to avoid a getChatAdministrators call on every message."""

    def __init__(self, ttl_seconds: int = 300):
        self.ttl = ttl_seconds
        self._cache: dict[int, tuple[float, set[int]]] = {}

    def invalidate(self, chat_id: int) -> None:
        self._cache.pop(chat_id, None)

    async def is_admin(self, bot: Bot, settings: Settings, chat_id: int, user_id: int) -> bool:
        if user_id in settings.admin_ids:
            return True
        if chat_id > 0:  # private chat
            return False
        now = time.monotonic()
        cached = self._cache.get(chat_id)
        if not cached or cached[0] <= now:
            try:
                admins = await bot.get_chat_administrators(chat_id)
                ids = {m.user.id for m in admins}
                self._cache[chat_id] = (now + self.ttl, ids)
                cached = self._cache[chat_id]
            except TelegramAPIError as exc:
                logger.warning("Could not load admins for chat %s: %s", chat_id, exc)
                return False
        return user_id in cached[1]


async def _delete_later(bot: Bot, chat_id: int, message_id: int, delay: float) -> None:
    await asyncio.sleep(delay)
    with contextlib.suppress(TelegramAPIError):
        await bot.delete_message(chat_id, message_id)


async def _restrict(bot: Bot, chat_id: int, user_id: int, permissions: ChatPermissions, until_date: datetime | None = None) -> bool:
    try:
        kwargs: dict[str, Any] = {
            "chat_id": chat_id,
            "user_id": user_id,
            "permissions": permissions,
            "use_independent_chat_permissions": True,
        }
        if until_date is not None:
            kwargs["until_date"] = until_date
        await bot.restrict_chat_member(**kwargs)
        return True
    except TelegramAPIError as exc:
        logger.warning("restrict_chat_member failed (chat=%s user=%s): %s", chat_id, user_id, exc)
        return False


def _user_name(user: User) -> str:
    return display_name(user.first_name, user.last_name, user.username)


def _mention(user: User) -> str:
    return mention_html(user.id, _user_name(user))


def _message_text(message: Message) -> str:
    return message.text or message.caption or ""


async def _issue_captcha(bot: Bot, db: Database, settings: Settings, chat_id: int, user: User) -> None:
    if user.is_bot:
        return
    token = db.create_captcha(chat_id, user.id, settings.captcha_timeout)
    if token is None:
        return  # an active captcha already exists for this member
    await _restrict(bot, chat_id, user.id, READ_ONLY)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ I'm human", callback_data=f"cap:{token}")]])
    try:
        sent = await bot.send_message(
            chat_id,
            texts.CAPTCHA.format(mention=_mention(user), minutes=settings.captcha_timeout // 60 or 1),
            reply_markup=kb,
        )
    except TelegramAPIError as exc:
        logger.warning("Could not send captcha in chat %s: %s", chat_id, exc)
        return
    asyncio.create_task(_expire_captcha(bot, db, settings, chat_id, token, user.id, sent.message_id))


async def _expire_captcha(bot: Bot, db: Database, settings: Settings, chat_id: int, token: str, user_id: int, message_id: int) -> None:
    await asyncio.sleep(settings.captcha_timeout + 2)
    row = db.get_captcha(token)
    if not row or row["solved_at"] is not None:
        return
    name = f"<a href='tg://user?id={user_id}'>this member</a>"
    with contextlib.suppress(TelegramAPIError):
        await bot.edit_message_text(
            texts.CAPTCHA_TIMED_OUT.format(mention=name),
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=None,
        )


async def _mute(bot: Bot, chat_id: int, user_id: int, minutes: int) -> bool:
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return await _restrict(bot, chat_id, user_id, READ_ONLY, until_date=until)


def build_router(settings: Settings, db: Database) -> Router:
    router = Router(name="guard")
    admins = AdminCache()

    # ── Commands ─────────────────────────────────────────────────────────────
    @router.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        if message.chat.type != ChatType.PRIVATE:
            return
        await message.answer(
            "🛡 <b>Chainlatch Guard Bot</b>\n\n"
            "I protect Telegram communities: button captcha for new members, anti-link filtering, "
            "warnings, mutes and quick admin commands.\n\n"
            "Add me to a group and grant <b>Delete messages</b> + <b>Ban users</b> permissions. "
            "Then type /help in the group."
        )

    @router.message(Command("rules"))
    async def cmd_rules(message: Message) -> None:
        await message.answer(settings.rules_text)

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        is_admin = await admins.is_admin(message.bot, settings, message.chat.id, message.from_user.id) if message.from_user else False
        await message.answer(texts.HELP_ADMIN if is_admin else texts.HELP_MEMBER)

    @router.message(Command("stats"))
    async def cmd_stats(message: Message) -> None:
        if not message.from_user or not await admins.is_admin(message.bot, settings, message.chat.id, message.from_user.id):
            await message.reply(texts.COMMAND_ADMIN_ONLY)
            return
        st = db.stats(message.chat.id, settings.strike_window_minutes * 60)
        await message.answer(
            "📊 <b>Guard stats</b>\n"
            f"Active warnings ({settings.strike_window_minutes} min window): <b>{st['active_warnings']}</b>\n"
            f"Captchas solved: <b>{st['captchas_solved']}</b>\n"
            f"Captchas pending: <b>{st['captchas_pending']}</b>"
        )

    async def _require_admin(message: Message) -> bool:
        if not message.from_user or not await admins.is_admin(message.bot, settings, message.chat.id, message.from_user.id):
            if message.chat.type != ChatType.PRIVATE:
                await message.reply(texts.COMMAND_ADMIN_ONLY)
            else:
                await message.answer(texts.COMMAND_ADMIN_ONLY)
            return False
        return True

    def _reply_target(message: Message) -> User | None:
        if message.reply_to_message and message.reply_to_message.from_user:
            return message.reply_to_message.from_user
        return None

    async def _no_target_hint(message: Message) -> None:
        await message.reply("Reply to the member's message with this command.")

    @router.message(Command("warn"))
    async def cmd_warn(message: Message, command: CommandObject) -> None:
        if not await _require_admin(message):
            return
        target = _reply_target(message)
        if target is None:
            await _no_target_hint(message)
            return
        if target.is_bot:
            await message.reply("Bots cannot be warned.")
            return
        if await admins.is_admin(message.bot, settings, message.chat.id, target.id):
            await message.reply("Admins cannot be warned.")
            return
        strikes = db.add_strike(message.chat.id, target.id, settings.strike_window_minutes * 60)
        muted = False
        if strikes >= settings.max_strikes:
            muted = await _mute(message.bot, message.chat.id, target.id, settings.mute_minutes)
        mention = mention_html(target.id, _user_name(target))
        reason = f"\nReason: {html.escape(command.args.strip())}" if command.args and command.args.strip() else ""
        if muted:
            text = texts.WARNING_MUTED.format(mention=mention, duration=format_minutes(settings.mute_minutes), strikes=strikes, max_strikes=settings.max_strikes) + reason
        else:
            text = texts.WARNING.format(mention=mention, strikes=strikes, max_strikes=settings.max_strikes) + reason
        await message.reply(text)

    @router.message(Command("mute"))
    async def cmd_mute(message: Message, command: CommandObject) -> None:
        if not await _require_admin(message):
            return
        target = _reply_target(message)
        if target is None:
            await _no_target_hint(message)
            return
        if target.is_bot:
            await message.reply("Bots cannot be muted.")
            return
        if await admins.is_admin(message.bot, settings, message.chat.id, target.id):
            await message.reply("Admins cannot be muted.")
            return
        minutes = parse_minutes(command.args, settings.mute_minutes)
        ok = await _mute(message.bot, message.chat.id, target.id, minutes)
        mention = mention_html(target.id, _user_name(target))
        if ok:
            await message.reply(f"🔇 {mention} muted for {format_minutes(minutes)}.")
        else:
            await message.reply("Could not mute that member — check my admin rights.")

    @router.message(Command("unmute"))
    async def cmd_unmute(message: Message) -> None:
        if not await _require_admin(message):
            return
        target = _reply_target(message)
        if target is None:
            await _no_target_hint(message)
            return
        db.clear_user_captchas(message.chat.id, target.id)
        ok = await _restrict(message.bot, message.chat.id, target.id, RESTORED)
        mention = mention_html(target.id, _user_name(target))
        await message.reply(f"🔊 {mention} can chat again." if ok else "Could not unmute that member — check my admin rights.")

    @router.message(Command("ban"))
    async def cmd_ban(message: Message, command: CommandObject) -> None:
        if not await _require_admin(message):
            return
        target = _reply_target(message)
        if target is None:
            await message.reply("Reply to the member's message with this command.")
            return
        if await admins.is_admin(message.bot, settings, message.chat.id, target.id):
            await message.reply("Admins cannot be banned.")
            return
        try:
            await message.bot.ban_chat_member(message.chat.id, target.id)
        except TelegramAPIError as exc:
            await message.reply(f"Could not ban that member: {exc}")
            return
        mention = mention_html(target.id, _user_name(target))
        await message.reply(f"🚫 {mention} removed from the group.")

    # ── New members → captcha ────────────────────────────────────────────────
    @router.message(F.new_chat_members)
    async def on_new_members(message: Message) -> None:
        for user in message.new_chat_members or []:
            if user.id == message.bot.id:
                continue
            await _issue_captcha(message.bot, db, settings, message.chat.id, user)

    @router.chat_member(ChatMemberUpdatedFilter(IS_NOT_MEMBER >> MEMBER))
    async def on_member_joined(event: ChatMemberUpdated) -> None:
        user = event.new_chat_member.user
        if user.id == event.bot.id:
            return
        await _issue_captcha(event.bot, db, settings, event.chat.id, user)

    # ── Captcha button ───────────────────────────────────────────────────────
    @router.callback_query(F.data.startswith("cap:"))
    async def on_captcha(callback: CallbackQuery) -> None:
        if not callback.data or not callback.from_user or not callback.message:
            return
        token = callback.data.removeprefix("cap:")
        row = db.get_captcha(token)
        if row is None:
            await callback.answer("This verification is no longer valid. Ask an admin to /unmute you.", show_alert=True)
            return
        if row["user_id"] != callback.from_user.id:
            await callback.answer(texts.CAPTCHA_WRONG_USER, show_alert=True)
            return
        if row["solved_at"] is not None:
            await callback.answer(texts.CAPTCHA_ALREADY)
            return
        if row["expires_at"] < int(time.time()):
            await callback.answer(texts.CAPTCHA_EXPIRED, show_alert=True)
            return
        if not db.solve_captcha(token, callback.from_user.id):
            await callback.answer(texts.CAPTCHA_EXPIRED, show_alert=True)
            return
        await _restrict(callback.bot, row["chat_id"], row["user_id"], RESTORED)
        mention = _mention(callback.from_user)
        with contextlib.suppress(TelegramAPIError):
            await callback.message.edit_text(texts.CAPTCHA_SOLVED.format(mention=mention), reply_markup=None)
        await callback.answer("Verified ✅")
        try:
            welcome = settings.welcome_text.format(mention=mention, name=html.escape(_user_name(callback.from_user)))
            await callback.bot.send_message(row["chat_id"], welcome)
        except (TelegramAPIError, KeyError, IndexError) as exc:
            logger.warning("Could not send welcome message: %s", exc)
        asyncio.create_task(_delete_later(callback.bot, row["chat_id"], callback.message.message_id, max(4, settings.warning_ttl)))

    # ── Link / forward moderation (must be last) ─────────────────────────────
    @router.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
    async def moderate(message: Message) -> None:
        user = message.from_user
        if user is None or user.is_bot:
            return
        if await admins.is_admin(message.bot, settings, message.chat.id, user.id):
            return
        violated = False
        if settings.block_links and contains_link(_message_text(message)):
            violated = True
        if settings.block_forwarded_channels:
            origin = getattr(message, "forward_origin", None)
            if origin is not None and getattr(origin, "type", None) == "channel":
                violated = True
        if not violated:
            return
        try:
            await message.delete()
        except TelegramAPIError as exc:
            logger.warning("Cannot delete message (grant 'Delete messages'): %s", exc)
            return
        strikes = db.add_strike(message.chat.id, user.id, settings.strike_window_minutes * 60)
        mention = _mention(user)
        if strikes >= settings.max_strikes:
            muted = await _mute(message.bot, message.chat.id, user.id, settings.mute_minutes)
            text = (
                texts.WARNING_MUTED.format(mention=mention, duration=format_minutes(settings.mute_minutes), strikes=strikes, max_strikes=settings.max_strikes)
                if muted
                else texts.WARNING.format(mention=mention, strikes=strikes, max_strikes=settings.max_strikes)
            )
        else:
            text = texts.WARNING.format(mention=mention, strikes=strikes, max_strikes=settings.max_strikes)
        try:
            warning = await message.answer(text)
            if settings.warning_ttl > 0:
                asyncio.create_task(_delete_later(message.bot, message.chat.id, warning.message_id, settings.warning_ttl))
        except TelegramAPIError as exc:
            logger.warning("Could not send warning: %s", exc)

    return router


def build_dispatcher(settings: Settings, db: Database) -> Dispatcher:
    dp = Dispatcher()
    dp.include_router(build_router(settings, db))
    return dp


async def _set_commands(bot: Bot) -> None:
    with contextlib.suppress(TelegramAPIError):
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="About Chainlatch Guard Bot"),
                BotCommand(command="rules", description="Community rules"),
                BotCommand(command="help", description="Commands"),
                BotCommand(command="stats", description="Moderation stats"),
                BotCommand(command="warn", description="Warn a member (reply)"),
                BotCommand(command="mute", description="Mute a member (reply)"),
                BotCommand(command="unmute", description="Unmute a member (reply)"),
                BotCommand(command="ban", description="Ban a member (reply)"),
            ]
        )


async def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    db = Database(settings.db_path)
    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    dp = build_dispatcher(settings, db)
    await _set_commands(bot)
    me = await bot.get_me()
    logger.info("Guard bot @%s started", me.username)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
