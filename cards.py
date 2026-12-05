"""Renders the match card posted in the community group."""
import json
from datetime import datetime
from html import escape
from pathlib import Path

from validate import fmt_range

LEVELS = ["Bronze", "Silver", "Gold", "Any level"]
GENDERS = ["Open to all", "Male only", "Female only"]
DURATIONS = [60, 90, 120]
MATCH_TYPES = ["Friendly", "Ranked"]
BALLS = ["Host brings balls", "Players bring balls"]
PAY_WHEN = ["Pay at court", "Pay before the game"]


def load_venues(path: str = "venues.json") -> list[dict]:
    return json.loads(Path(path).read_text())


def _get(m, key):
    try:
        return m[key]
    except (KeyError, IndexError):
        return None


def render(m, left: int) -> str:
    when = fmt_range(m["start_ts"], _get(m, "duration_min"))
    price = f"${m['price']} each" if m["price"] else "Free"
    if m["price"] and _get(m, "pay_when"):
        price += f" ({m['pay_when'].lower()})"
    status = {"cancelled": "❌ CANCELLED", "expired": "⏱ Ended", "full": "✅ FULL"}.get(m["status"])
    head = status or f"🎾 Need {left} more"
    place = escape(m["venue_name"]) + (f" · {escape(m['court'])}" if m["court"] else "")
    who = escape(m["gender"]) + (f" · {escape(_get(m, 'match_type'))}" if _get(m, "match_type") else "")
    money = f"💲 {price}" + (f" · 🎾 {escape(_get(m, 'balls'))}" if _get(m, "balls") else "")
    lines = [
        f"<b>{head}</b> · {escape(m['level'])}",
        f"📍 {place}",
        f"🕖 {when}",
        f"👥 {who}",
        money,
    ]
    if m["notes"]:
        lines.append(f"📝 {escape(m['notes'])}")
    lines.append(f"Host: {escape(m['host_name'])}")
    if not status:
        lines.append(f"Spots left: {left}")
    return "\n".join(lines)
