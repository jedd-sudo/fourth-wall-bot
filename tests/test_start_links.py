"""/start links from the website and Instagram (t.me/<bot>?start=<tag>): each tag is counted per day
with nothing about the person (B1), a tag ending in -nl goes straight to the newsletter question (B3),
the bot's own join_* and matches payloads behave as before, and the guide opens with joining the group (B4).
Telegram and Neon are faked, so these run offline."""
import asyncio
import sqlite3
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

# Importing test_find_a_game first sets the env vars bot.py reads at import time.
from test_find_a_game import Chat, add_match, make_ctx  # noqa: F401

import bot
import guides
from db import DB
from validate import SGT, clean_tag, is_reserved_payload

# Distinctive values, so a leak into the counts table or the logs can't hide.
UID, USERNAME, FIRST = 987654321, "sam_private_handle", "Samantha"


class FakePlayers:
    """Stands in for Neon. ask=False means they already answered or skipped the email question."""

    enabled = True

    def __init__(self, ask=True, fail=False):
        self.ask, self.fail, self.calls = ask, fail, []

    def open_email_step(self, *args):
        self.calls.append(("open", *args))
        if self.fail:
            raise RuntimeError("Neon unreachable")
        return self.ask


class ClosedPlayers:
    enabled = False


@pytest.fixture
def games(monkeypatch):
    d = DB(":memory:")
    monkeypatch.setattr(bot, "db", d)
    return d


@pytest.fixture
def neon(monkeypatch):
    p = FakePlayers()
    monkeypatch.setattr(bot, "players", p)
    return p


def update():
    msg = SimpleNamespace(text="/start", reply_text=AsyncMock())
    user = SimpleNamespace(id=UID, username=USERNAME, first_name=FIRST, full_name=f"{FIRST} Tan")
    return SimpleNamespace(effective_chat=Chat(), effective_user=user, message=msg, effective_message=msg, callback_query=None)


def start(payload=None):
    up, ctx = update(), make_ctx(args=[payload] if payload is not None else None)
    asyncio.run(bot.start(up, ctx))
    return up, ctx


def replies(up):
    return [c.args[0] for c in up.message.reply_text.await_args_list]


def counts(d):
    return d.conn.execute("SELECT day, tag, n FROM start_counts ORDER BY tag").fetchall()


def today():
    return datetime.now(SGT).date().isoformat()


# ---------- B1: tag cleaning, same rules as botLink() in the website's src/lib/site.ts ----------
@pytest.mark.parametrize("raw,exp", [
    ("web-home-top", "web-home-top"),
    ("Web-Home-TOP", "web-home-top"),
    ("ig_bio-nl", "ig_bio-nl"),
    ("rank e1!", "rank-e1-"),
    ("café", "caf-"),
    ("x" * 80, "x" * 64),
    ("", ""),
])
def test_clean_tag_matches_the_site(raw, exp):
    assert clean_tag(raw) == exp


@pytest.mark.parametrize("tag,reserved", [
    ("join_5", True), ("join_abc", True), ("matches", True),
    ("web-home-top", False), ("matches-nl", False), ("web-join_5", False),
])
def test_reserved_payloads(tag, reserved):
    assert is_reserved_payload(tag) is reserved


# ---------- B1: counting ----------
def test_each_start_link_adds_one_to_todays_count(games, neon):
    start("web-home-top")
    start("web-home-top")
    start("Web-Home-Top")  # cleaned to the same tag
    start("ig-bio")
    assert [tuple(r) for r in counts(games)] == [(today(), "ig-bio", 1), (today(), "web-home-top", 3)]


def test_the_count_table_holds_no_personal_data(games, neon):
    start("web-home-top")
    cols = [r["name"] for r in games.conn.execute("PRAGMA table_info(start_counts)")]
    assert cols == ["day", "tag", "n"]
    stored = " ".join(str(v) for row in games.conn.execute("SELECT * FROM start_counts") for v in row)
    for private in (str(UID), USERNAME, FIRST):
        assert private not in stored


def test_plain_start_counts_nothing(games, neon):
    start()
    assert counts(games) == []


def test_tags_are_never_logged(games, monkeypatch, caplog):
    monkeypatch.setattr(bot, "players", FakePlayers(fail=True))  # this warning names the user id
    start("web-secret-tag")
    start("web-secret-tag-nl")
    assert str(UID) in caplog.text  # the failure was logged...
    assert "web-secret-tag" not in caplog.text  # ...but the tag never is


def test_a_counting_failure_never_blocks_start(games, neon, monkeypatch):
    def broken(*a):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(games, "count_start", broken)
    up, _ = start("web-home-top")
    assert replies(up)[0] == bot.guide_text()


def test_new_tags_past_the_daily_cap_share_one_row(games):
    for i in range(5):
        games.count_start("2026-12-06", f"tag-{i}", max_tags=3)
    games.count_start("2026-12-06", "tag-0", max_tags=3)  # an existing tag still counts as itself
    rows = {r["tag"]: r["n"] for r in games.conn.execute("SELECT tag, n FROM start_counts")}
    assert rows == {"tag-0": 2, "tag-1": 1, "tag-2": 1, "(other)": 2}


def test_an_existing_database_gets_the_new_table(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE matches (id INTEGER PRIMARY KEY)")
    old.commit()
    old.close()
    d = DB(path)
    d.count_start("2026-12-06", "web-home-top")
    assert d.conn.execute("SELECT n FROM start_counts").fetchone()[0] == 1


# ---------- reserved payloads: behaviour unchanged, never counted ----------
def test_join_link_still_requests_and_is_not_counted(games, neon):
    mid = add_match(games)
    up, _ = start(f"join_{mid}")
    assert up.effective_chat.texts() == ["✅ Request sent. I'll message you when the host replies."]
    assert counts(games) == [] and neon.calls == []


def test_matches_link_still_lists_games_and_is_not_counted(games, neon):
    up, _ = start("matches")
    texts = up.effective_chat.texts()
    assert texts[0].startswith("No open games right now") and texts[-1] == guides.ASK_EMAIL
    assert counts(games) == []


@pytest.mark.parametrize("payload", ["join_abc", "JOIN_5", "MATCHES"])
def test_other_reserved_shapes_act_like_plain_start_and_are_not_counted(games, neon, payload):
    up, ctx = start(payload)
    assert replies(up)[0] == bot.guide_text()
    assert up.effective_chat.texts() == [guides.ASK_EMAIL]
    assert counts(games) == []


# ---------- B3: one-tap newsletter (-nl) ----------
def test_nl_link_asks_a_returning_player_straight_away(games, neon):
    neon.ask = False  # skipped the question before, or answered it long ago
    up, ctx = start("web-nl")
    assert replies(up) == []  # no guide: straight to the question
    assert up.effective_chat.texts() == [guides.ASK_EMAIL]
    assert bot.waiting_for_email(ctx)
    assert neon.calls == [("open", UID, USERNAME, FIRST)]


def test_nl_link_uses_the_newsletter_commands_text_and_window(games, neon):
    neon.ask = False
    up, ctx = start("ig-bio-nl")
    news_up, news_ctx = update(), make_ctx()
    asyncio.run(bot.newsletter_cmd(news_up, news_ctx))
    assert up.effective_chat.sent == news_up.effective_chat.sent
    asked = ctx.user_data["ask_email"]
    ctx.user_data["ask_email"] = asked - bot.EMAIL_WAIT + 5
    assert bot.waiting_for_email(ctx)
    ctx.user_data["ask_email"] = asked - bot.EMAIL_WAIT - 1
    assert not bot.waiting_for_email(ctx)


def test_nl_link_gives_a_new_player_the_first_run_steps(games, neon):
    up, ctx = start("web-home-nl")  # neon.ask=True: never answered, e.g. first time here
    assert neon.calls == [("open", UID, USERNAME, FIRST)]  # the players row is recorded first
    assert replies(up) == [bot.guide_text()]  # the guide and its menu buttons, as on a first /start
    assert up.message.reply_text.await_args.kwargs["reply_markup"] == bot.main_menu()
    assert up.effective_chat.texts() == [guides.ASK_EMAIL]  # asked once, not twice
    assert bot.waiting_for_email(ctx)


def test_nl_link_still_asks_when_neon_is_down(games, neon):
    neon.fail = True  # can't tell new from returning: show the guide, then ask like /newsletter does
    up, ctx = start("web-nl")
    assert replies(up) == [bot.guide_text()]
    assert up.effective_chat.texts() == [guides.ASK_EMAIL]


def test_nl_link_is_a_plain_start_while_sign_up_is_closed(games, monkeypatch):
    monkeypatch.setattr(bot, "players", ClosedPlayers())
    up, ctx = start("web-nl")
    assert replies(up) == [bot.guide_text()]
    assert up.effective_chat.texts() == [] and not bot.waiting_for_email(ctx)


def test_nl_link_is_counted_too(games, neon):
    start("Web-NL")
    assert [tuple(r) for r in counts(games)] == [(today(), "web-nl", 1)]


@pytest.mark.parametrize("payload", ["nl", "nl-web", "web-nlx", "web_nl"])
def test_only_a_dash_nl_ending_means_newsletter(games, neon, payload):
    neon.ask = False
    up, ctx = start(payload)
    assert replies(up) == [bot.guide_text()]  # a plain /start
    assert up.effective_chat.texts() == [] and not bot.waiting_for_email(ctx)


# ---------- B4: the guide leads with joining the group ----------
def test_joining_the_group_is_the_first_step(monkeypatch):
    monkeypatch.setattr(bot, "INVITE_LINK", "https://t.me/+invite123")
    text = bot.guide_text()
    join = text.index("join the community group")
    assert join < text.index("Looking for a game?") < text.index("Need a 4th?")
    assert join < text.index("https://t.me/+invite123") < text.index("Looking for a game?")
    assert text.count("https://t.me/+invite123") == 1  # no second copy at the end any more
    assert text.count("You must be in") == 1  # the old Good to know bullet moved, not copied


def test_guide_without_an_invite_link_has_no_placeholder(monkeypatch):
    monkeypatch.setattr(bot, "INVITE_LINK", "")
    text = bot.guide_text()
    assert "{" not in text and "join the community group" in text


def test_help_sends_the_same_guide(monkeypatch):
    monkeypatch.setattr(bot, "INVITE_LINK", "https://t.me/+invite123")
    up = update()
    asyncio.run(bot.help_cmd(up, make_ctx()))
    assert replies(up) == [bot.guide_text()]
