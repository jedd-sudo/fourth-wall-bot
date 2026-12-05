"""Guest flow: Find a game, Request to join from the list, /start links, captcha welcome.
Telegram is mocked, so these run offline."""
import asyncio
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Set before importing bot so it never touches a real database, venues path or group.
os.environ["DB_PATH"] = ":memory:"
os.environ["VENUES_FILE"] = str(ROOT / "venues.json")
os.environ["GROUP_ID"] = "-100123"
os.environ["BOT_TOKEN"] = "123456:TEST"
# Empty, not unset: load_dotenv() never overrides a variable that exists, so a real .env can't reach Neon or Beehiiv.
os.environ["DATABASE_URL"] = ""
os.environ["BEEHIIV_API_KEY"] = ""
os.environ["BEEHIIV_PUBLICATION_ID"] = ""

import bot  # noqa: E402
from db import DB  # noqa: E402
from telegram import Update, User  # noqa: E402
from telegram.ext import Application, ConversationHandler  # noqa: E402

GUEST = 10


class Chat:
    """Stands in for a private chat and records what the bot sends."""

    def __init__(self, chat_type="private"):
        self.type = chat_type
        self.sent = []

    async def send_message(self, text, **kw):
        self.sent.append((text, kw))

    def texts(self):
        return [t for t, _ in self.sent]


def make_update(uid=GUEST, callback_data=None, chat_type="private"):
    user = SimpleNamespace(id=uid, username=f"user{uid}", full_name=f"User {uid}", first_name=f"User{uid}")
    q = None
    if callback_data:
        q = SimpleNamespace(
            data=callback_data, from_user=user, answer=AsyncMock(),
            edit_message_reply_markup=AsyncMock(), edit_message_text=AsyncMock(),
        )
    return SimpleNamespace(effective_chat=Chat(chat_type), effective_user=user, callback_query=q)


def make_ctx(member=True, args=None):
    tg = SimpleNamespace(
        username="FourthWallPadelBot",
        get_chat_member=AsyncMock(return_value=SimpleNamespace(status="member" if member else "left")),
        send_message=AsyncMock(),
        approve_chat_join_request=AsyncMock(),
        decline_chat_join_request=AsyncMock(),
    )
    return SimpleNamespace(bot=tg, args=args or [], bot_data={}, user_data={})


@pytest.fixture
def db(monkeypatch):
    d = DB(":memory:")
    monkeypatch.setattr(bot, "db", d)
    return d


def add_match(d, minutes_ahead=120, **over):
    f = dict(
        host_id=1, host_username="host", host_name="Host", venue_id="skypark-padel",
        venue_name="SkyPark Padel (Ulu Pandan)", court="", start_ts=int(time.time()) + minutes_ahead * 60,
        level="Silver", gender="Open to all", price=None, needed=2,
        duration_min=90, match_type="Friendly", balls="Host brings balls",
    )
    f.update(over)
    return d.create_match(**f)


def buttons(kw):
    return [b for row in kw["reply_markup"].inline_keyboard for b in row]


def test_menu_has_find_a_game():
    first_row = [b.text for b in bot.main_menu().keyboard[0]]
    assert first_row == [bot.MENU_FIND, bot.MENU_POST]


def test_find_games_lists_soonest_open_games(db):
    later = add_match(db, minutes_ahead=300)
    soon = add_match(db, minutes_ahead=60, venue_id="other", venue_name="Some Club")
    add_match(db, host_id=GUEST)  # guest's own match: hidden
    add_match(db, minutes_ahead=-5)  # started already: hidden
    db.set_status(add_match(db), "full")
    db.set_status(add_match(db), "cancelled")
    up = make_update()
    asyncio.run(bot.find_games(up, make_ctx()))

    texts = up.effective_chat.texts()
    assert len(texts) == 3, texts
    assert texts[0].startswith("🔎 Open games")
    assert up.effective_chat.sent[0][1]["reply_markup"] == bot.main_menu()
    assert "Some Club" in texts[1] and "SkyPark" in texts[2]
    soon_buttons = buttons(up.effective_chat.sent[1][1])
    assert [b.callback_data for b in soon_buttons] == [f"rq:{soon}"]  # no booking link for an "other" venue
    later_buttons = buttons(up.effective_chat.sent[2][1])
    assert later_buttons[0].callback_data == f"rq:{later}"
    assert later_buttons[1].url.startswith("https://playtomic.com/")


def test_find_games_caps_the_list(db):
    for i in range(bot.FIND_LIMIT + 2):
        add_match(db, minutes_ahead=60 + i)
    up = make_update()
    asyncio.run(bot.find_games(up, make_ctx()))
    texts = up.effective_chat.texts()
    assert len(texts) == 1 + bot.FIND_LIMIT + 1
    assert texts[-1] == f"Showing the {bot.FIND_LIMIT} soonest. The rest are in the group."


def test_find_games_is_members_only(db):
    add_match(db)
    up = make_update()
    asyncio.run(bot.find_games(up, make_ctx(member=False)))
    assert len(up.effective_chat.sent) == 1
    assert up.effective_chat.texts()[0].startswith("Join the community first to see open games")


def test_find_games_when_nothing_is_open(db):
    up = make_update()
    asyncio.run(bot.find_games(up, make_ctx()))
    assert up.effective_chat.texts() == [
        "No open games right now. New ones are posted in the group as hosts add them, or post your own with /post."
    ]


def test_find_games_ignores_groups(db):
    add_match(db)
    up = make_update(chat_type="supergroup")
    asyncio.run(bot.find_games(up, make_ctx()))
    assert up.effective_chat.sent == []


def test_request_from_list_reaches_the_host(db):
    mid = add_match(db)
    up = make_update(callback_data=f"rq:{mid}")
    ctx = make_ctx()
    asyncio.run(bot.request_from_list(up, ctx))

    assert db.pending_count_for_user(GUEST) == 1
    assert up.effective_chat.texts() == ["✅ Request sent. I'll message you when the host replies."]
    host_id, host_text = ctx.bot.send_message.await_args.args
    assert host_id == 1 and "User 10 (@user10) wants to join" in host_text
    up.callback_query.answer.assert_awaited()
    up.callback_query.edit_message_reply_markup.assert_awaited_once_with(reply_markup=None)


def test_request_from_list_when_match_filled_meanwhile(db):
    mid = add_match(db)
    db.set_status(mid, "full")
    up = make_update(callback_data=f"rq:{mid}")
    ctx = make_ctx()
    asyncio.run(bot.request_from_list(up, ctx))
    assert up.effective_chat.texts() == ["This match is no longer open."]
    assert db.pending_count_for_user(GUEST) == 0
    ctx.bot.send_message.assert_not_awaited()
    up.callback_query.edit_message_reply_markup.assert_not_awaited()


def test_request_twice_is_refused(db):
    mid = add_match(db)
    asyncio.run(bot.request_from_list(make_update(callback_data=f"rq:{mid}"), make_ctx()))
    again = make_update(callback_data=f"rq:{mid}")
    asyncio.run(bot.request_from_list(again, make_ctx()))
    assert again.effective_chat.texts() == ["You've already requested this match."]


def test_start_link_from_captcha_opens_the_list(db):
    add_match(db)
    up = make_update()
    asyncio.run(bot.start(up, make_ctx(args=["matches"])))
    assert up.effective_chat.texts()[0].startswith("🔎 Open games")


def test_start_join_link_from_group_card_still_works(db):
    mid = add_match(db)
    up = make_update()
    ctx = make_ctx(args=[f"join_{mid}"])
    asyncio.run(bot.start(up, ctx))
    assert up.effective_chat.texts() == ["✅ Request sent. I'll message you when the host replies."]
    assert up.effective_chat.sent[0][1]["reply_markup"] == bot.main_menu()
    ctx.bot.send_message.assert_awaited_once()


# ---------- handler wiring in main() ----------
@pytest.fixture
def app(monkeypatch):
    """The real Application from main(), stopped before it starts polling."""
    built = []
    monkeypatch.setattr(Application, "run_polling", lambda self, **kw: built.append(self))
    monkeypatch.setattr(bot, "TOKEN", "123456:TEST")
    bot.main()
    a = built[0]
    a.bot._bot_user = User(id=42, is_bot=True, first_name="Bot", username="FourthWallPadelBot")
    return a


def message_update(a, text, chat_type="private"):
    msg = {
        "message_id": 1, "date": 1_700_000_000, "text": text,
        "chat": {"id": GUEST, "type": chat_type}, "from": {"id": GUEST, "is_bot": False, "first_name": "G"},
    }
    if text.startswith("/"):
        msg["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    return Update.de_json({"update_id": 1, "message": msg}, a.bot)


def callback_update(a, data):
    msg = {"message_id": 2, "date": 1_700_000_000, "chat": {"id": GUEST, "type": "private"}, "text": "card"}
    cq = {"id": "c1", "chat_instance": "ci", "data": data, "message": msg,
          "from": {"id": GUEST, "is_bot": False, "first_name": "G"}}
    return Update.de_json({"update_id": 2, "callback_query": cq}, a.bot)


def routed_to(a, update):
    """The callback of the first group-0 handler that accepts the update, as PTB picks it.
    A ConversationHandler has no single callback, so it is returned itself."""
    for h in a.handlers[0]:
        if h.check_update(update):
            return getattr(h, "callback", h)
    return None


def test_new_entry_points_are_routed(app):
    assert routed_to(app, message_update(app, "/matches")) is bot.find_games
    assert routed_to(app, message_update(app, bot.MENU_FIND)) is bot.find_games
    assert routed_to(app, callback_update(app, "rq:5")) is bot.request_from_list
    assert routed_to(app, message_update(app, "/start matches")) is bot.start
    assert routed_to(app, message_update(app, bot.MENU_FIND, chat_type="supergroup")) is None


def test_post_conversation_does_not_eat_the_find_button(app):
    conv = next(h for h in app.handlers[0] if isinstance(h, ConversationHandler))
    time_text = [h for h in conv.states[bot.TIME] if not h.callback.__name__.startswith(("go_back", "pick_"))][0]
    assert time_text.check_update(message_update(app, "7pm"))
    assert not time_text.check_update(message_update(app, bot.MENU_FIND))


def test_captcha_pass_points_to_find_a_game(db):
    up = make_update(callback_data="cap:9")
    ctx = make_ctx()
    ctx.bot_data["captcha"] = {GUEST: {"answer": 9, "chat": -100123, "tries": 0}}
    asyncio.run(bot.on_captcha(up, ctx))
    ctx.bot.approve_chat_join_request.assert_awaited_once_with(-100123, GUEST)
    text = up.callback_query.edit_message_text.await_args.args[0]
    markup = up.callback_query.edit_message_text.await_args.kwargs["reply_markup"]
    assert text.startswith("✅ You're in! Tap Find a game")
    assert markup.inline_keyboard[0][0].url == "https://t.me/FourthWallPadelBot?start=matches"
