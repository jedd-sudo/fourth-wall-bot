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


def parse_time_options(text: str) -> list[str]:
    """Reads a time of day. Returns [] if unreadable, one HH:MM if clear, two (AM, PM) if ambiguous.
    Accepts 19:00, 7pm, 7:30pm, 5.30pm, 5 30 pm, 1930, 515.
    No am/pm: 13-23 and 0 are 24-hour; 12 is noon; 1-6 means PM (nobody plays padel at 5am);
    7-11 is ambiguous, so the bot asks."""
    t = (text or "").strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d{1,2})(?:[:.]?(\d{2}))?(am|pm)?", t)
    if not m:
        return []
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if not (0 <= mi <= 59):
        return []
    if ap:
        if not (1 <= h <= 12):
            return []
        h = h % 12 + (12 if ap == "pm" else 0)
        return [f"{h:02d}:{mi:02d}"]
    if not (0 <= h <= 23):
        return []
    if h == 0 or h >= 12:
        return [f"{h:02d}:{mi:02d}"]
    if h <= 6:
        return [f"{h + 12:02d}:{mi:02d}"]
    return [f"{h:02d}:{mi:02d}", f"{h + 12:02d}:{mi:02d}"]


def parse_time(text: str) -> str | None:
    """HH:MM when the time is clear, None if unreadable or ambiguous (7-11 with no am/pm)."""
    opts = parse_time_options(text)
    return opts[0] if len(opts) == 1 else None


def fmt_clock(hhmm: str) -> str:
    h, m = int(hhmm[:2]), hhmm[3:]
    return f"{h % 12 or 12}:{m} {'AM' if h < 12 else 'PM'}"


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


def fmt_range(ts: int, minutes: int | None) -> str:
    """e.g. 'Sat 5 Dec, 19:00-20:30'. Without a duration, just the start."""
    if not minutes:
        return fmt_when(ts)
    end = datetime.fromtimestamp(ts + minutes * 60, SGT)
    return f"{fmt_when(ts)}-{end:%H:%M}"


def fmt_day(d) -> str:
    return f"{d:%a} {d.day} {d:%b}"


_NOT_TAG = re.compile(r"[^a-z0-9_-]")


def clean_tag(raw: str) -> str:
    """A /start link tag (t.me/<bot>?start=web-home-top), cleaned the way the website's botLink()
    builds it: lower-case, anything outside a-z 0-9 _ - becomes '-', at most 64 characters."""
    return _NOT_TAG.sub("-", (raw or "").lower())[:64]


def is_reserved_payload(tag: str) -> bool:
    """The bot's own /start payloads: join_<id> from a match card, matches from the captcha welcome."""
    return tag.startswith("join_") or tag == "matches"


def parse_ids(raw: str | None) -> frozenset[int]:
    """Telegram user ids from an env var such as ADMIN_IDS="12345, 67890". Anything else is ignored."""
    return frozenset(int(x) for x in re.split(r"[\s,]+", raw or "") if x.isdigit())


_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_EMAIL_ADDRESS = re.compile(r"[a-z0-9._%+'-]+@(?:" + _LABEL + r"\.)+[a-z]{2,}")


def parse_email(text: str) -> str | None:
    """A newsletter email address, trimmed and lower-cased, or None if it doesn't look like one."""
    email = (text or "").strip().lower()
    if len(email) > 254 or ".." in email or not _EMAIL_ADDRESS.fullmatch(email):
        return None
    return email
