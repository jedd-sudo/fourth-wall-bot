"""/stats (B2): admins listed in ADMIN_IDS get aggregate counts for the last 7 and 30 days.
Everyone else gets the silence any unknown command gets. The reply never names anyone."""
import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

# Importing test_find_a_game first sets the env vars bot.py reads at import time.
from test_find_a_game import Chat, add_match, routed_to  # noqa: F401

import bot
from db import DB
from telegram import Update, User
from telegram.constants import ParseMode
from telegram.ext import Application
from validate import SGT, parse_ids

ADMIN, STRANGER = 5550001, 5550002
# 15:00 on 6 Dec 2026, Singapore time. The 7-day window starts 30 Nov 00:00, the 30-day one 7 Nov 00:00.
NOW = int(datetime(2026, 12, 6, 15, 0, tzinfo=SGT).timestamp())


def sgt(y, m, d, hh=12, mm=0):
    return int(datetime(y, m, d, hh, mm, tzinfo=SGT).timestamp())


class FakeNeon:
    enabled = True

    def __init__(self, result=(2, 5, 9), fail=False):
        self.result, self.fail, self.calls = result, fail, []

    def email_counts(self, since7, since30):
        self.calls.append((since7, since30))
        if self.fail:
            raise RuntimeError("Neon unreachable")
        return self.result


class ClosedNeon:
    enabled = False


@pytest.fixture
def games(monkeypatch):
    d = DB(":memory:")
    monkeypatch.setattr(bot, "db", d)
    return d


@pytest.fixture
def neon(monkeypatch):
    n = FakeNeon()
    monkeypatch.setattr(bot, "players", n)
    return n


@pytest.fixture
def admins(monkeypatch):
    monkeypatch.setattr(bot, "ADMIN_IDS", frozenset({ADMIN}))


def created(d, table, row_id, ts):
    d.conn.execute(f"UPDATE {table} SET created_ts=? WHERE id=?", (ts, row_id))
    d.conn.commit()


def seed(d):
    """Games, requests and approvals across the window edges, with personal details that must never show."""
    def game(ts, host):
        mid = add_match(d, host_id=host, host_username=f"host{host}_private", host_name=f"Hostina{host}")
        created(d, "matches", mid, ts)
        return mid

    def request(mid, ts, user, approved=False):
        jid = d.add_join(mid, user, f"guest{user}_private", f"Guestina{user}")
        created(d, "joins", jid, ts)
        if approved:
            d.set_join_status(jid, "approved")

    g1 = game(sgt(2026, 12, 5), 900000001)          # in both windows
    g2 = game(sgt(2026, 11, 30, 0, 0), 900000002)   # first minute of the 7-day window
    g3 = game(sgt(2026, 11, 29, 23, 59), 900000003)  # 30-day window only
    game(sgt(2026, 11, 1), 900000004)                # older than both
    request(g1, sgt(2026, 12, 6, 9), 900000011, approved=True)
    request(g1, sgt(2026, 12, 6, 10), 900000012)
    request(g2, sgt(2026, 11, 20), 900000011, approved=True)  # same guest, earlier: not new this week
    request(g3, sgt(2026, 11, 2), 900000013, approved=True)   # older than both
    request(g3, sgt(2026, 11, 2), 900000001)   # host 1's first activity is old: not a new player
    d.count_start("2026-12-06", "web-home-top")
    d.count_start("2026-12-06", "web-home-top")
    d.count_start("2026-11-30", "ig-bio-nl")
    d.count_start("2026-11-29", "web-rank-e1")
    d.count_start("2026-11-06", "too-old")


def report(now=NOW):
    return asyncio.run(bot.build_stats(now))


def row(text, label):
    """The (7-day, 30-day) numbers on the table line that ends with label."""
    for line in text.replace("<pre>", "").replace("</pre>", "").splitlines():
        if line.endswith("  " + label):
            seven, thirty = line.split()[:2]
            return seven, thirty
    raise AssertionError(f"no row {label!r} in:\n{text}")


def update(uid, chat_type="private"):
    msg = SimpleNamespace(text="/stats", reply_text=AsyncMock())
    user = SimpleNamespace(id=uid, username="someone", first_name="Some", full_name="Some One")
    return SimpleNamespace(effective_chat=Chat(chat_type), effective_user=user, message=msg, effective_message=msg)


# ---------- ADMIN_IDS ----------
@pytest.mark.parametrize("raw,exp", [
    ("123, 456 ,abc,,-7", {123, 456}),
    ("123 456", {123, 456}),
    ("", set()),
    (None, set()),
])
def test_parse_admin_ids(raw, exp):
    assert parse_ids(raw) == exp


# ---------- gating ----------
def test_non_admins_get_no_answer(games, neon, admins):
    up = update(STRANGER)
    asyncio.run(bot.stats_cmd(up, SimpleNamespace()))
    up.message.reply_text.assert_not_awaited()
    assert up.effective_chat.sent == [] and neon.calls == []


def test_nobody_is_admin_when_admin_ids_is_unset(games, neon, monkeypatch):
    monkeypatch.setattr(bot, "ADMIN_IDS", frozenset())
    up = update(ADMIN)
    asyncio.run(bot.stats_cmd(up, SimpleNamespace()))
    up.message.reply_text.assert_not_awaited()


def test_admins_get_the_report(games, neon, admins):
    up = update(ADMIN)
    asyncio.run(bot.stats_cmd(up, SimpleNamespace()))
    up.message.reply_text.assert_awaited_once()
    assert up.message.reply_text.await_args.kwargs["parse_mode"] == ParseMode.HTML
    assert "Bot stats" in up.message.reply_text.await_args.args[0]


@pytest.fixture
def admin_app(monkeypatch):
    """The real Application from main(), with one admin, stopped before it starts polling."""
    monkeypatch.setattr(bot, "ADMIN_IDS", frozenset({ADMIN}))
    built = []
    monkeypatch.setattr(Application, "run_polling", lambda self, **kw: built.append(self))
    monkeypatch.setattr(bot, "TOKEN", "123456:TEST")
    bot.main()
    a = built[0]
    a.bot._bot_user = User(id=42, is_bot=True, first_name="Bot", username="FourthWallPadelBot")
    return a


def command(a, text, uid, chat_type="private"):
    msg = {
        "message_id": 1, "date": 1_700_000_000, "text": text,
        "chat": {"id": uid, "type": chat_type}, "from": {"id": uid, "is_bot": False, "first_name": "G"},
        "entities": [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}],
    }
    return Update.de_json({"update_id": 1, "message": msg}, a.bot)


def test_stats_routing_matches_an_unknown_command_for_everyone_else(admin_app):
    assert routed_to(admin_app, command(admin_app, "/stats", ADMIN)) is bot.stats_cmd
    assert routed_to(admin_app, command(admin_app, "/nosuchcommand", STRANGER)) is None  # an unknown command
    assert routed_to(admin_app, command(admin_app, "/stats", STRANGER)) is None  # handled the same way
    assert routed_to(admin_app, command(admin_app, "/stats", ADMIN, chat_type="supergroup")) is None  # DMs only


# ---------- the numbers ----------
def test_counts_for_the_last_7_and_30_days(games, neon):
    seed(games)
    text = report()
    assert row(text, "games posted") == ("2", "3")
    assert row(text, "join requests") == ("2", "3")
    assert row(text, "approved") == ("1", "2")
    assert row(text, "new players") == ("2", "4")  # 7d: host 2 and guest 12; 30d adds host 3 and guest 11
    assert row(text, "emails") == ("2", "5")
    assert "9 on file" in text
    assert row(text, "web-home-top") == ("2", "2")
    assert row(text, "ig-bio-nl") == ("1", "1")
    assert row(text, "web-rank-e1") == ("0", "1")
    assert "too-old" not in text


def test_neon_gets_the_same_window_starts(games, neon):
    report()
    since7, since30 = neon.calls[0]
    assert since7 == datetime(2026, 11, 30, tzinfo=SGT)
    assert since30 == datetime(2026, 11, 7, tzinfo=SGT)


def test_the_report_holds_aggregates_only(games, neon):
    seed(games)
    text = report()
    for private in ("_private", "Hostina", "Guestina", "9000000", "@", "tg://"):
        assert private not in text


def test_emails_say_not_connected_without_database_url(games, monkeypatch):
    monkeypatch.setattr(bot, "players", ClosedNeon())
    text = report()
    assert "not connected" in text
    assert "on file" not in text


def test_a_neon_error_never_breaks_the_report(games, monkeypatch):
    monkeypatch.setattr(bot, "players", FakeNeon(fail=True))
    text = report()
    assert "unavailable" in text and "games posted" in text


def test_empty_bot(games, neon):
    text = report()
    assert row(text, "games posted") == ("0", "0")
    assert "No /start links counted yet." in text


def test_long_tag_lists_are_cut_short(games, neon):
    for i in range(bot.STATS_TAG_ROWS + 3):
        games.count_start("2026-12-06", f"tag-{i:02d}")
    text = report()
    assert "+3 more" in text
    assert len(text) < 4096  # one Telegram message
