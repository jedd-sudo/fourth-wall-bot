import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import cards
from db import DB
from validate import clean_text, contains_link, parse_price, parse_time


@pytest.mark.parametrize("t", [
    "https://x.com/a", "www.foo.sg", "join t.me/spam", "t . me/abc", "wa.me/6591234567",
    "dm me @bob123", "call 9123 4567", "mail me a@b.com", "visit foo.com", "foo dot com",
    "bit.ly/xyz",
])
def test_blocks_links_and_contacts(t):
    assert contains_link(t)


@pytest.mark.parametrize("t", ["Court 3, booked under my name", "Bring balls pls", "Level around 3.5, chill game"])
def test_allows_normal_text(t):
    assert not contains_link(t)
    assert clean_text(t, 80)[1] is None


def test_mentions_allowed_in_chat_only():
    assert not contains_link("@bob123 see you there", allow_mentions=True)
    assert contains_link("@bob123 see you there")


def test_text_limits():
    assert clean_text("x" * 100, 80)[1]
    assert clean_text("   ", 80)[1]


@pytest.mark.parametrize("raw,exp", [
    ("7pm", "19:00"), ("7:30pm", "19:30"), ("19:30", "19:30"), ("1930", "19:30"),
    ("5.30pm", "17:30"), ("5:30 pm", "17:30"), ("5 30pm", "17:30"), ("530pm", "17:30"), ("12am", "00:00"), ("12pm", "12:00"), ("25:00", None), ("soon", None),
])
def test_parse_time(raw, exp):
    assert parse_time(raw) == exp


def test_parse_price():
    assert parse_price("$15") == 15 and parse_price("0") is None and parse_price("999") is None


def make_match(db, **over):
    f = dict(host_id=1, host_username="host", host_name="Host", venue_id="v", venue_name="Venue",
             court="Court 1", start_ts=int(time.time()) + 3600, level="Silver",
             gender="Open to all", price=None, needed=2)
    f.update(over)
    return db.create_match(**f)


def test_join_flow_and_full():
    db = DB(":memory:")
    mid = make_match(db)
    j1 = db.add_join(mid, 10, "a", "A")
    j2 = db.add_join(mid, 11, "b", "B")
    assert db.add_join(mid, 10, "a", "A") is None  # no duplicate requests
    assert db.spots_left(mid) == 2
    db.set_join_status(j1, "approved")
    assert db.spots_left(mid) == 1
    db.set_join_status(j2, "approved")
    assert db.spots_left(mid) == 0


def test_expiry_and_limits():
    db = DB(":memory:")
    old = make_match(db, start_ts=int(time.time()) - 10)
    new = make_match(db)
    assert [m["id"] for m in db.expired_open_matches(int(time.time()))] == [old]
    assert db.active_match_count(1, int(time.time())) == 1
    assert db.pending_count_for_user(99) == 0
    db.add_join(new, 99, "z", "Z")
    assert db.pending_count_for_user(99) == 1


def test_open_matches_soonest_first():
    db = DB(":memory:")
    now = int(time.time())
    later = make_match(db, start_ts=now + 7200)
    soon = make_match(db, start_ts=now + 3600)
    make_match(db, host_id=7, start_ts=now + 1800)  # the asking player's own match
    make_match(db, start_ts=now - 60)  # already started
    db.set_status(make_match(db), "full")
    db.set_status(make_match(db), "cancelled")
    assert [m["id"] for m in db.open_matches(now, exclude_host=7)] == [soon, later]
    assert len(db.open_matches(now)) == 3
    assert [m["id"] for m in db.open_matches(now, exclude_host=7, limit=1)] == [soon]


def test_card_render_escapes_html():
    db = DB(":memory:")
    mid = make_match(db, court="<b>Court</b> 1", price=15, gender="Female only")
    text = cards.render(db.get_match(mid), 2)
    assert "&lt;b&gt;" in text and "$15 each" in text and "Female only" in text


def test_dates_are_windows_safe():
    from datetime import date
    from validate import fmt_day, fmt_when, start_timestamp
    assert fmt_when(start_timestamp("2026-12-05", "19:00")) == "Sat 5 Dec, 19:00"
    assert fmt_day(date(2026, 12, 5)) == "Sat 5 Dec"
