"""Input validation: keep links, handles and phone numbers out of free text."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

SGT = ZoneInfo("Asia/Singapore")

_TLDS = r"(com|sg|net|org|io|co|app|link|me|gl|ly|xyz|info|biz|club|page)"
_LINK = re.compile(
    r"(https?\s*:|www\s*\.|t\s*\.\s*me\b|telegram\s*\.\s*me|wa\s*\.\s*me|bit\s*\.\s*ly|"
    r"[a-z0-9-]+\s*\.\s*" + _TLDS + r"\b|\bdot\s*" + _TLDS + r"\b)",
    re.I,
)
_HANDLE = re.compile(r"@\w{3,}")
_PHONE = re.compile(r"(\+?\d[\s-]?){8,}")
_EMAIL = re.compile(r"\S+@\S+\.\S+")


def contains_link(text: str, allow_mentions: bool = False) -> bool:
    """True if text has a URL, domain, invite link, email or phone number.
    @mentions are blocked too unless allow_mentions (fine in chat, not in match fields)."""
    if not text:
        return False
    if _LINK.search(text) or _EMAIL.search(text) or _PHONE.search(text):
        return True
    return False if allow_mentions else bool(_HANDLE.search(text))


def clean_text(text: str, max_len: int) -> tuple[str | None, str | None]:
    """Returns (clean_text, error)."""
    t = " ".join((text or "").split())
    if not t:
        return None, "Please type something."
    if len(t) > max_len:
        return None, f"Too long (max {max_len} characters)."
    if contains_link(t):
        return None, "No links, @handles, emails or phone numbers please. Contact details are shared automatically once you approve a player."
    return t, None


def parse_time(text: str) -> str | None:
    """Accepts 19:00, 7pm, 7:30pm, 5.30pm, 5 30 pm, 1930. Returns HH:MM or None."""
    t = (text or "").strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d{1,2})(?:[:.]?(\d{2}))?(am|pm)?", t)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return f"{h:02d}:{mi:02d}"


def start_timestamp(date_str: str, hhmm: str) -> int:
    dt = datetime.strptime(f"{date_str} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=SGT)
    return int(dt.timestamp())


def parse_price(text: str) -> int | None:
    m = re.fullmatch(r"\$?\s*(\d{1,3})", (text or "").strip())
    if not m:
        return None
    v = int(m.group(1))
    return v if 1 <= v <= 200 else None


def fmt_when(ts: int, comma: bool = True) -> str:
    """e.g. 'Sat 5 Dec, 19:00'. Portable: avoids %-d, which crashes on Windows."""
    dt = datetime.fromtimestamp(ts, SGT)
    return f"{dt:%a} {dt.day} {dt:%b}{',' if comma else ''} {dt:%H:%M}"


def fmt_day(d) -> str:
    return f"{d:%a} {d.day} {d:%b}"
