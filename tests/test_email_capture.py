"""Optional newsletter step: ASK_EMAIL after /start, /skip, /newsletter, saving to Neon (players)
and subscribing on Beehiiv. Neon and Beehiiv are faked, so these run offline."""
import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

# Importing test_find_a_game first sets the env vars bot.py reads at import time.
from test_find_a_game import Chat, add_match, app, make_ctx, message_update, routed_to  # noqa: F401  (app is a fixture)

import bot
import guides
from db import DB
from newsletter import Beehiiv
from players import Players
from validate import parse_email

USER = 10


class FakePlayers:
    """Stands in for Neon. Records calls; fail=True acts like Neon being unreachable."""

    enabled = True

    def __init__(self, ask=True, fail=False):
        self.ask, self.fail, self.calls = ask, fail, []

    def _call(self, name, *args):
        self.calls.append((name, *args))
        if self.fail:
            raise RuntimeError("Neon unreachable")

    def open_email_step(self, *args):
        self._call("open", *args)
        return self.ask

    def save_email(self, *args):
        self._call("save", *args)

    def skip_email(self, *args):
        self._call("skip", *args)


class FakeBeehiiv:
    def __init__(self):
        self.emails = []

    async def subscribe(self, email):
        self.emails.append(email)
        return True


@pytest.fixture
def neon(monkeypatch):
    p = FakePlayers()
    monkeypatch.setattr(bot, "players", p)
    return p


@pytest.fixture
def beehiiv(monkeypatch):
    b = FakeBeehiiv()
    monkeypatch.setattr(bot, "newsletter", b)
    return b


@pytest.fixture
def games(monkeypatch):
    d = DB(":memory:")
    monkeypatch.setattr(bot, "db", d)
    return d


def update(text=None):
    msg = SimpleNamespace(text=text, reply_text=AsyncMock())
    user = SimpleNamespace(id=USER, username="sam", first_name="Sam", full_name="Sam Tan")
    return SimpleNamespace(effective_chat=Chat(), effective_user=user, message=msg, effective_message=msg, callback_query=None)


def replies(up):
    return [c.args[0] for c in up.message.reply_text.await_args_list]


def waiting_ctx(asked_ago=0):
    ctx = make_ctx()
    ctx.user_data["ask_email"] = time.time() - asked_ago
    return ctx


# ---------- when the question is asked ----------
def test_first_start_shows_the_guide_then_asks_for_email(neon):
    up, ctx = update("/start"), make_ctx()
    asyncio.run(bot.start(up, ctx))
    assert replies(up)[0] == bot.guide_text()
    assert up.effective_chat.texts() == [guides.ASK_EMAIL]
    assert neon.calls == [("open", USER, "sam", "Sam")]
    assert bot.waiting_for_email(ctx)


def test_no_question_once_answered_or_skipped(neon):
    neon.ask = False
    up, ctx = update("/start"), make_ctx()
    asyncio.run(bot.start(up, ctx))
    assert up.effective_chat.texts() == []
    assert not bot.waiting_for_email(ctx)


def test_captcha_link_lists_games_then_asks(neon, games):
    up = update("/start matches")
    asyncio.run(bot.start(up, make_ctx(args=["matches"])))
    texts = up.effective_chat.texts()
    assert texts[0].startswith("No open games right now") and texts[-1] == guides.ASK_EMAIL


def test_join_link_never_asks(neon, games):
    mid = add_match(games)
    up = update(f"/start join_{mid}")
    asyncio.run(bot.start(up, make_ctx(args=[f"join_{mid}"])))
    assert up.effective_chat.texts() == ["✅ Request sent. I'll message you when the host replies."]
    assert neon.calls == []


def test_neon_down_never_blocks_start(neon):
    neon.fail = True
    up, ctx = update("/start"), make_ctx()
    asyncio.run(bot.start(up, ctx))
    assert replies(up)[0] == bot.guide_text()
    assert up.effective_chat.texts() == []
    assert not bot.waiting_for_email(ctx)


def test_step_is_off_without_database_url(monkeypatch):
    monkeypatch.setattr(bot, "players", Players(None))
    up, ctx = update("/start"), make_ctx()
    asyncio.run(bot.start(up, ctx))
    assert up.effective_chat.texts() == [] and not bot.waiting_for_email(ctx)
    up = update("/newsletter")
    asyncio.run(bot.newsletter_cmd(up, ctx))
    assert replies(up) == ["Newsletter sign-up isn't open yet."]


def test_newsletter_command_asks_any_time_without_touching_neon(neon):
    up, ctx = update("/newsletter"), make_ctx()
    asyncio.run(bot.newsletter_cmd(up, ctx))
    assert up.effective_chat.texts() == [guides.ASK_EMAIL]
    assert bot.waiting_for_email(ctx) and neon.calls == []


# ---------- answering ----------
def test_email_is_saved_to_neon_then_subscribed_on_beehiiv(neon, beehiiv):
    up, ctx = update("  Sam.Tan@Example.COM "), waiting_ctx()
    asyncio.run(bot.on_text(up, ctx))
    assert neon.calls == [("save", USER, "sam", "Sam", "sam.tan@example.com")]
    assert beehiiv.emails == ["sam.tan@example.com"]
    assert replies(up)[0].startswith("✅ You're on the list for The Fourth Wall newsletter.")
    assert not bot.waiting_for_email(ctx)


def test_bad_email_asks_again_and_saves_nothing(neon, beehiiv):
    up, ctx = update("sam at gmail"), waiting_ctx()
    asyncio.run(bot.on_text(up, ctx))
    assert replies(up) == ["That doesn't look like an email address. Send it again, or tap /skip."]
    assert neon.calls == [] and beehiiv.emails == []
    assert bot.waiting_for_email(ctx)


def test_neon_save_failure_says_sorry_and_skips_beehiiv(neon, beehiiv):
    neon.fail = True
    up = update("sam@example.com")
    asyncio.run(bot.on_text(up, waiting_ctx()))
    assert replies(up) == ["Sorry, I couldn't save that just now. Try /newsletter again later."]
    assert beehiiv.emails == []


def test_skip_records_the_answer(neon):
    up, ctx = update("/skip"), waiting_ctx()
    asyncio.run(bot.skip_email(up, ctx))
    assert neon.calls == [("skip", USER, "sam", "Sam")]
    assert replies(up) == ["No problem. Send /newsletter any time if you change your mind."]
    assert not bot.waiting_for_email(ctx)


def test_skip_with_nothing_asked(neon):
    up = update("/skip")
    asyncio.run(bot.skip_email(up, make_ctx()))
    assert replies(up) == ["Nothing to skip right now."] and neon.calls == []


def test_question_expires(neon, beehiiv):
    up, ctx = update("sam@example.com"), waiting_ctx(asked_ago=bot.EMAIL_WAIT + 1)
    asyncio.run(bot.on_text(up, ctx))
    assert neon.calls == [] and replies(up) == []  # treated as ordinary text, which the bot ignores


def test_email_question_and_number_share_never_overlap(games, monkeypatch):
    up, ctx = update("/newsletter"), make_ctx()
    ctx.user_data["share_to"] = 5
    asyncio.run(bot.ask_email(up, ctx))
    assert "share_to" not in ctx.user_data

    monkeypatch.setattr(games, "are_matched", lambda a, b: True)
    q = SimpleNamespace(data="ph:5", from_user=SimpleNamespace(id=USER), answer=AsyncMock(),
                        message=SimpleNamespace(reply_text=AsyncMock()))
    asyncio.run(bot.share_number_start(SimpleNamespace(callback_query=q), ctx))
    assert ctx.user_data == {"share_to": 5}


def test_routing(app):
    assert routed_to(app, message_update(app, "/skip")) is bot.skip_email
    assert routed_to(app, message_update(app, "/newsletter")) is bot.newsletter_cmd
    assert routed_to(app, message_update(app, "sam@example.com")) is bot.on_text
    assert routed_to(app, message_update(app, "/start")) is bot.start
    assert routed_to(app, message_update(app, "/newsletter", chat_type="supergroup")) is None


def test_guides_mention_the_newsletter():
    assert "/newsletter" in guides.BOT_START and "/skip" in guides.ASK_EMAIL
    assert ("newsletter", "Get our newsletter by email") in guides.COMMANDS


# ---------- email parsing ----------
@pytest.mark.parametrize("raw,exp", [
    ("a@b.co", "a@b.co"),
    ("  Sam.Tan+padel@Example.COM ", "sam.tan+padel@example.com"),
    ("o'neil@mail.example.sg", "o'neil@mail.example.sg"),
])
def test_parse_email_accepts(raw, exp):
    assert parse_email(raw) == exp


@pytest.mark.parametrize("raw", [
    "", "sam", "sam@", "@x.com", "sam@x", "sam @x.com", "a..b@x.com", "sam@x..com",
    "sam@-x.com", "sam@x.c", "x" * 250 + "@a.com", "sam@x.com extra",
])
def test_parse_email_rejects(raw):
    assert parse_email(raw) is None


# ---------- Beehiiv request ----------
def beehiiv_with(handler):
    return Beehiiv("key123", "pub_abc", transport=httpx.MockTransport(handler))


def test_beehiiv_sends_the_documented_request():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": {"id": "sub_1", "status": "active"}})

    assert asyncio.run(beehiiv_with(handler).subscribe("sam@example.com")) is True
    r = seen[0]
    assert r.method == "POST"
    assert str(r.url) == "https://api.beehiiv.com/v2/publications/pub_abc/subscriptions"
    assert r.headers["Authorization"] == "Bearer key123"
    body = json.loads(r.content)
    assert body["email"] == "sam@example.com"
    assert body["reactivate_existing"] is False and body["send_welcome_email"] is True
    assert body["utm_source"] == "telegram"


def test_beehiiv_errors_are_logged_without_the_email(caplog):
    assert asyncio.run(beehiiv_with(lambda r: httpx.Response(401, json={"errors": []})).subscribe("sam@example.com")) is False

    def down(request):
        raise httpx.ConnectError("no route", request=request)

    assert asyncio.run(beehiiv_with(down).subscribe("sam@example.com")) is False
    assert "HTTP 401" in caplog.text and "ConnectError" in caplog.text
    assert "sam@example.com" not in caplog.text


def test_beehiiv_off_without_keys():
    calls = []
    b = Beehiiv("", None, transport=httpx.MockTransport(lambda r: calls.append(r)))
    assert not b.enabled
    assert asyncio.run(b.subscribe("sam@example.com")) is False and calls == []


def test_players_off_without_url():
    assert not Players(None).enabled and not Players("  ").enabled and Players("postgresql://x").enabled
