"""Renders the match card posted in the community group."""
import json
from datetime import datetime
from html import escape
from pathlib import Path

from validate import fmt_when

LEVELS = ["Bronze", "Silver", "Gold", "Any level"]
GENDERS = ["Open to all", "Male only", "Female only"]


def load_venues(path: str = "venues.json") -> list[dict]:
    return json.loads(Path(path).read_text())


def render(m, left: int) -> str:
    when = fmt_when(m["start_ts"])
    price = f"${m['price']} each" if m["price"] else "Free"
    status = {"cancelled": "❌ CANCELLED", "expired": "⏱ Ended", "full": "✅ FULL"}.get(m["status"])
    head = status or f"🎾 Need {left} more"
    lines = [
        f"<b>{head}</b> · {escape(m['level'])}",
        f"📍 {escape(m['venue_name'])} · {escape(m['court'])}",
        f"🕖 {when}",
        f"👥 {escape(m['gender'])} · 💲 {price}",
    ]
    if m["notes"]:
        lines.append(f"📝 {escape(m['notes'])}")
    lines.append(f"Host: {escape(m['host_name'])}")
    if not status:
        lines.append(f"Spots left: {left}")
    return "\n".join(lines)
