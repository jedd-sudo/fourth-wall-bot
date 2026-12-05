"""Sharing a phone number after a match: only Telegram's contact button counts, and typing a
number gets a reply instead of silence. Also checks the brand name in the guides."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

# Importing test_find_a_game first sets the env vars bot.py reads at import time.
from test_find_a_game import app, message_update, routed_to  # noqa: F401  (app is a fixture)

import bot
import guides
from telegram.ext import ConversationHandler


def text_update(text):
    msg = SimpleNamespace(text=text, reply_text=AsyncMock())
    return SimpleNamespace(message=msg, effective_user=SimpleNamespace(id=10))


def test_typed_number_gets_a_reply_and_the_button_again():
    up = text_update("9123 4567")
    ctx = SimpleNamespace(user_data={"share_to": 1})
    asyncio.run(bot.share_typed(up, ctx))
    text = up.message.reply_text.await_args.args[0]
    keyboard = up.message.reply_text.await_args.kwargs["reply_markup"].keyboard
    assert text.startswith("To share your number, tap 📱 Send my number below.")
    assert keyboard[0][0].request_contact is True
    assert keyboard[1][0].text == "Cancel"
    assert ctx.user_data == {"share_to": 1}  # still waiting for the button


def test_typed_text_is_ignored_when_no_share_is_waiting():
    up = text_update("hello")
    asyncio.run(bot.share_typed(up, SimpleNamespace(user_data={})))
    up.message.reply_text.assert_not_awaited()


def test_typed_text_reaches_the_catch_all_only_after_everything_else(app):
    assert routed_to(app, message_update(app, "9123 4567")) is bot.on_text  # passes it to share_typed
    assert routed_to(app, message_update(app, "Cancel")) is bot.cancel_share
    assert routed_to(app, message_update(app, bot.MENU_FIND)) is bot.find_games
    assert isinstance(routed_to(app, message_update(app, bot.MENU_POST)), ConversationHandler)  # starts /post
    assert routed_to(app, message_update(app, "/matches")) is bot.find_games
    assert routed_to(app, message_update(app, "9123 4567", chat_type="supergroup")) is None


def test_guides_use_the_brand_name():
    assert "Welcome to The Fourth Wall</b>" in guides.BOT_START
    assert "Welcome to The Fourth Wall | Padel SG" in guides.GROUP_PIN
    assert "to Fourth Wall" not in guides.BOT_START + guides.GROUP_PIN
