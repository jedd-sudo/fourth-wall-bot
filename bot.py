"""need-a-4th: a Telegram bot for finding players for padel and pickleball matches.

Run:  cp .env.example .env && python bot.py
"""
import asyncio
import logging
import os
import random
import re
import time
from datetime import datetime, timedelta

from telegram import (
    ChatPermissions,
    KeyboardButton,
    MenuButtonCommands,
    ReplyKeyboardMarkup,
    InlineKeyboardButton as Btn,
    InlineKeyboardMarkup as Markup,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatJoinRequestHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import cards
import guides
from db import DB
from newsletter import Beehiiv
from players import Players
from validate import (
    SGT, clean_tag, clean_text, contains_link, fmt_clock, fmt_day, fmt_range, fmt_when, is_reserved_payload,
    parse_email, parse_ids, parse_price, parse_time_options, start_timestamp,
)

from dotenv import load_dotenv

load_dotenv()  # reads .env next to bot.py (works on Windows, Mac, Linux)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("need4th")

TOKEN = os.environ.get("BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
GROUP_ID = int(os.environ.get("GROUP_ID", "0"))
INVITE_LINK = os.environ.get("COMMUNITY_INVITE_LINK", "").strip().replace("https://https://", "https://")  # the bot's own text may contain it
MAX_ACTIVE_MATCHES = int(os.environ.get("MAX_ACTIVE_MATCHES", "3"))
MAX_PENDING_REQUESTS = int(os.environ.get("MAX_PENDING_REQUESTS", "5"))
# Telegram user ids allowed to use /stats, comma-separated. Unset = nobody.
ADMIN_IDS = parse_ids(os.environ.get("ADMIN_IDS"))

# On hosts with a persistent /data folder (FadeHost, Railway volume, Docker), keep the database there.
DEFAULT_DB = "/data/need4th.db" if os.path.isdir("/data") else "need4th.db"
db = DB(os.environ.get("DB_PATH", DEFAULT_DB))
# Optional newsletter step: emails go to Neon's players table, then to Beehiiv. Unset = step off.
players = Players(os.environ.get("DATABASE_URL"))
newsletter = Beehiiv(os.environ.get("BEEHIIV_API_KEY"), os.environ.get("BEEHIIV_PUBLICATION_ID"))
EMAIL_WAIT = 15 * 60  # seconds a typed message still counts as the answer to the email question
VENUES =cards.load_venues(os.environ.get("VENUES_FILE", "venues.json"))
VENUE_BY_ID = {v["id"]: v for v in VENUES}
AREA_ORDER = ["Central", "East", "North-East", "West", "South"]
AREAS = [a for a in AREA_ORDER if any(v["area"] == a for v in VENUES)] + sorted(
    {v["area"] for v in VENUES} - set(AREA_ORDER)
)

(VENUE, VENUE_OTHER, DATE, TIME, DURATION, LEVEL, GENDER, PAID, PRICE, SPOTS, DETAILS, COURT, NOTES, CONFIRM) = range(14)

RULES = (
    "Community rules:\n"
    "• No links, ads or promos\n"
    "• No sharing phone numbers publicly (the bot shares contacts after a host approves)\n"
    "• Be respectful; show up or tell your host\n"
)

MENU_FIND = "🔎 Find a game"
MENU_POST = "🎾 Post a match"
MENU_MY = "📋 My matches"
MENU_HELP = "❓ How it works"
FIND_LIMIT = 5  # open games listed by Find a game / /matches


def main_menu():
    """Persistent buttons shown above the keyboard in the bot chat."""
    return ReplyKeyboardMarkup(
        [[KeyboardButton(MENU_FIND), KeyboardButton(MENU_POST)], [KeyboardButton(MENU_MY), KeyboardButton(MENU_HELP)]],
        resize_keyboard=True, is_persistent=True,
    )


# ---------- helpers ----------
async def is_member(ctx: ContextTypes.DEFAULT_TYPE, uid: int) -> bool:
    try:
        cm = await ctx.bot.get_chat_member(GROUP_ID, uid)
        return cm.status in ("member", "administrator", "creator", "restricted")
    except Exception:
        return False


def keyboard_rows(items, prefix, per_row=2):
    rows, row = [], []
    for i, label in enumerate(items):
        row.append(Btn(label, callback_data=f"{prefix}:{i}"))
        if len(row) == per_row:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


async def ask(update: Update, text: str, rows=None):
    markup = Markup(rows) if rows else None
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, reply_markup=markup)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup)


def booking_rows(match):
    venue = VENUE_BY_ID.get(match["venue_id"])
    if venue and venue.get("booking_url"):
        return [[Btn("🔗 Venue booking page", url=venue["booking_url"])]]
    return []


def card_markup(ctx, match, left):
    if match["status"] != "open" or left <= 0:
        return None
    rows = [[Btn("🙋 Request to join", url=f"https://t.me/{ctx.bot.username}?start=join_{match['id']}")]]
    return Markup(rows + booking_rows(match))


async def refresh_card(ctx, match_id: int):
    m = db.get_match(match_id)
    if not m or not m["card_msg_id"]:
        return
    left = db.spots_left(match_id)
    try:
        await ctx.bot.edit_message_text(
            chat_id=GROUP_ID,
            message_id=m["card_msg_id"],
            text=cards.render(m, left),
            parse_mode=ParseMode.HTML,
            reply_markup=card_markup(ctx, m, left),
        )
    except Exception as e:  # message deleted, unchanged, etc.
        log.warning("card refresh failed for %s: %s", match_id, e)


# ---------- /start, /help ----------
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        return
    arg = ctx.args[0] if ctx.args else ""
    if arg.startswith("join_"):
        try:
            return await request_join(update, ctx, int(arg[5:]))
        except ValueError:
            pass
    # A link from the website or Instagram, e.g. t.me/<bot>?start=web-home-top. Counted per day, nothing about who.
    tag = clean_tag(arg)
    if tag and not is_reserved_payload(tag):
        count_start(tag)
        if tag.endswith("-nl"):  # "I want the newsletter" links, e.g. web-nl
            return await newsletter_link(update, ctx)
    if arg == "matches":  # link from the captcha welcome: t.me/<bot>?start=matches
        await find_games(update, ctx)
    else:
        await send_guide(update)
    await offer_newsletter(update, ctx)  # not after a join link: that guest is mid-request


def count_start(tag: str):
    """Adds 1 to today's count for a /start link tag. Never blocks /start. Logs neither the tag nor the user."""
    try:
        db.count_start(datetime.now(SGT).date().isoformat(), tag)
    except Exception as e:
        log.warning("could not count a /start link: %s", type(e).__name__)


def guide_text() -> str:
    """The /start and /help guide, with the group's invite link in its first step when one is set."""
    return guides.BOT_START.replace(guides.INVITE_LINK_SLOT, f": {INVITE_LINK}" if INVITE_LINK else "")


async def send_guide(update: Update):
    await update.effective_message.reply_text(
        guide_text(), parse_mode=ParseMode.HTML, disable_web_page_preview=True, reply_markup=main_menu()
    )


async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        await send_guide(update)


# ---------- optional newsletter email: the ASK_EMAIL step, /skip, /newsletter ----------
def who(update: Update):
    u = update.effective_user
    return u.id, u.username, u.first_name


def waiting_for_email(ctx: ContextTypes.DEFAULT_TYPE) -> bool:
    asked = ctx.user_data.get("ask_email")
    return asked is not None and time.time() - asked < EMAIL_WAIT


async def ask_email(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.pop("share_to", None)  # one typed answer pending at a time
    ctx.user_data["ask_email"] = time.time()
    await update.effective_chat.send_message(guides.ASK_EMAIL, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


async def offer_newsletter(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """After /start, asks for an email until the player sends one or taps /skip. Never blocks /start."""
    if not players.enabled:
        return
    try:
        ask_now = await asyncio.to_thread(players.open_email_step, *who(update))
    except Exception as e:
        log.warning("players: could not open the email step for %s: %s", update.effective_user.id, e)
        return
    if ask_now:
        await ask_email(update, ctx)


async def newsletter_link(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """/start from a link whose tag ends in -nl: straight to the email question, as /newsletter asks it,
    even for someone who skipped it before or answered long ago. Someone who has never answered
    (a new player, say) gets the usual first /start: player recorded, guide with menu, then the question."""
    if not players.enabled:  # sign-up isn't open: a plain /start
        return await send_guide(update)
    try:
        never_answered = await asyncio.to_thread(players.open_email_step, *who(update))
    except Exception as e:  # can't tell new from returning, so show the guide; still ask, like /newsletter
        log.warning("players: could not open the email step for %s: %s", update.effective_user.id, e)
        never_answered = True
    if never_answered:
        await send_guide(update)
    await ask_email(update, ctx)


async def newsletter_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Sign up, or change the saved email, any time."""
    if not players.enabled:
        return await update.message.reply_text("Newsletter sign-up isn't open yet.")
    await ask_email(update, ctx)


async def skip_email(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not waiting_for_email(ctx):
        return await update.message.reply_text("Nothing to skip right now.", reply_markup=main_menu())
    ctx.user_data.pop("ask_email", None)
    try:
        await asyncio.to_thread(players.skip_email, *who(update))
    except Exception as e:  # they'll just be asked again on their next /start
        log.warning("players: could not record a skip for %s: %s", update.effective_user.id, e)
    await update.message.reply_text(
        "No problem. Send /newsletter any time if you change your mind.", reply_markup=main_menu()
    )


async def got_email(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    email = parse_email(update.message.text)
    if not email:
        return await update.message.reply_text("That doesn't look like an email address. Send it again, or tap /skip.")
    ctx.user_data.pop("ask_email", None)
    try:
        await asyncio.to_thread(players.save_email, *who(update), email)
    except Exception as e:
        log.warning("players: could not save the email for %s: %s", update.effective_user.id, e)
        return await update.message.reply_text(
            "Sorry, I couldn't save that just now. Try /newsletter again later.", reply_markup=main_menu()
        )
    await update.message.reply_text(
        "✅ You're on the list for The Fourth Wall newsletter. If a confirmation email arrives, tap its link to finish.",
        reply_markup=main_menu(),
    )
    await newsletter.subscribe(email)  # logs failures; the email is already safe in Neon


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Private text no other handler took: the answer to the email question, or a typed phone number."""
    if waiting_for_email(ctx):
        return await got_email(update, ctx)
    await share_typed(update, ctx)


# ---------- join flow ----------
async def request_join(update: Update, ctx: ContextTypes.DEFAULT_TYPE, match_id: int) -> bool:
    """Sends the host a join request. Called from a card's /start link or a Find a game button.
    Returns True when a request was sent."""
    u = update.effective_user
    say = update.effective_chat.send_message
    m = db.get_match(match_id)
    if not m or m["status"] != "open":
        await say("This match is no longer open.")
        return False
    if not await is_member(ctx, u.id):
        await say(f"Join the community first, then tap again. {INVITE_LINK}")
        return False
    if u.id == m["host_id"]:
        await say("That's your own match 🙂")
        return False
    if db.pending_count_for_user(u.id) >= MAX_PENDING_REQUESTS:
        await say("You have too many pending requests. Wait for hosts to reply.")
        return False
    jid = db.add_join(match_id, u.id, u.username, u.full_name)
    if jid is None:
        await say("You've already requested this match.")
        return False
    # The menu keyboard here gives guests who arrived from a group card the bot's buttons too.
    await say("✅ Request sent. I'll message you when the host replies.", reply_markup=main_menu())
    who = f"{u.full_name}" + (f" (@{u.username})" if u.username else "")
    await ctx.bot.send_message(
        m["host_id"],
        f"🙋 {who} wants to join your match at {m['venue_name']} "
        f"({fmt_range(m['start_ts'], m['duration_min']).replace(',', '')}).",
        reply_markup=Markup([[Btn("✅ Approve", callback_data=f"ap:{jid}"), Btn("✖ Decline", callback_data=f"dc:{jid}")]]),
    )
    return True


# ---------- Find a game (/matches) ----------
async def find_games(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Lists the soonest open games, each with a Request to join button.
    Members only: the group is private, so its games are too."""
    if update.effective_chat.type != "private":
        return
    u = update.effective_user
    say = update.effective_chat.send_message
    if not await is_member(ctx, u.id):
        return await say(f"Join the community first to see open games: {INVITE_LINK}", reply_markup=main_menu())
    games = [
        m for m in db.open_matches(int(time.time()), exclude_host=u.id, limit=FIND_LIMIT + 1)
        if db.spots_left(m["id"]) > 0
    ]
    if not games:
        return await say(
            "No open games right now. New ones are posted in the group as hosts add them, or post your own with /post.",
            reply_markup=main_menu(),
        )
    await say("🔎 Open games, soonest first. Tap Request to join and I'll pass it to the host.", reply_markup=main_menu())
    for m in games[:FIND_LIMIT]:
        rows = [[Btn("🙋 Request to join", callback_data=f"rq:{m['id']}")]] + booking_rows(m)
        await say(cards.render(m, db.spots_left(m["id"])), parse_mode=ParseMode.HTML, reply_markup=Markup(rows))
    if len(games) > FIND_LIMIT:
        await say(f"Showing the {FIND_LIMIT} soonest. The rest are in the group.")


async def request_from_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Request to join tapped on a Find a game card."""
    q = update.callback_query
    await q.answer()
    try:
        match_id = int(q.data.split(":")[1])
    except ValueError:
        return
    if await request_join(update, ctx, match_id):
        await q.edit_message_reply_markup(reply_markup=None)


async def host_decision(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    action, jid = q.data.split(":")
    j = db.get_join(int(jid))
    m = db.get_match(j["match_id"]) if j else None
    if not j or not m or q.from_user.id != m["host_id"]:
        return await q.answer("Not allowed.", show_alert=True)
    if j["status"] != "pending":
        return await q.answer("Already handled.")
    if action == "dc":
        db.set_join_status(j["id"], "declined")
        await q.edit_message_text(f"Declined {j['name']}.")
        await ctx.bot.send_message(j["user_id"], "Sorry, the host couldn't fit you in this time.")
        return
    if m["status"] != "open" or db.spots_left(m["id"]) <= 0:
        return await q.edit_message_text("That match is already full or closed.")
    db.set_join_status(j["id"], "approved")
    left = db.spots_left(m["id"])
    if left == 0:
        db.set_status(m["id"], "full")
    await q.edit_message_text(f"✅ Approved {j['name']}. Spots left: {left}")
    when = fmt_range(m["start_ts"], m["duration_min"])
    place = m["venue_name"] + (f" · {m['court']}" if m["court"] else "")
    price = ("$%d each" % m["price"]) + (f" ({m['pay_when'].lower()})" if m["pay_when"] else "") if m["price"] else "Free"
    host_ref = contact_ref(m["host_id"], m["host_name"], m["host_username"])
    player_ref = contact_ref(j["user_id"], j["name"], j["username"])
    await ctx.bot.send_message(
        j["user_id"],
        f"🎉 You're in!\n📍 {esc(place)}\n🕖 {when}\n💲 {esc(price)}\n"
        f"{esc(' · '.join(x for x in (m['match_type'], m['balls']) if x))}\n"
        f"Host: {host_ref}\n\nMessage your host to confirm the details.",
        parse_mode=ParseMode.HTML, reply_markup=share_number_markup(m["host_id"], "host"),
    )
    await ctx.bot.send_message(
        m["host_id"],
        f"📇 Your player: {player_ref}\nThey have your contact too.",
        parse_mode=ParseMode.HTML, reply_markup=share_number_markup(j["user_id"], "player"),
    )
    if left == 0:
        await ctx.bot.send_message(m["host_id"], "Your match is now full 🎾")
    await refresh_card(ctx, m["id"])


def esc(text) -> str:
    from html import escape
    return escape(str(text or ""))


def contact_ref(uid: int, name: str, username: str | None) -> str:
    """A tappable Telegram contact. Includes the @username when there is one."""
    link = f'<a href="tg://user?id={uid}">{esc(name)}</a>'
    return f"{link} (@{esc(username)})" if username else link


def share_number_markup(other_id: int, who: str):
    return Markup([[Btn(f"📱 Also share my number with the {who}", callback_data=f"ph:{other_id}")]])


async def share_number_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Optional. The user chooses to send their own phone number to the person they were matched with."""
    q = update.callback_query
    other = int(q.data.split(":")[1])
    if not db.are_matched(q.from_user.id, other):
        return await q.answer("Not allowed.", show_alert=True)
    ctx.user_data.pop("ask_email", None)  # one typed answer pending at a time
    ctx.user_data["share_to"] = other
    await q.answer()
    await q.message.reply_text(
        "Tap the button below to send your number to them. Only they will see it. Skip this if you'd rather not.",
        reply_markup=share_keyboard(),
    )


def share_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📱 Send my number", request_contact=True)], [KeyboardButton("Cancel")]],
        resize_keyboard=True, one_time_keyboard=True,
    )


async def share_typed(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Text typed while a number share is waiting. Only the contact button counts, because
    Telegram vouches that the number is the sender's own, so a typed number is never passed on."""
    if "share_to" not in ctx.user_data:
        return
    await update.message.reply_text(
        "To share your number, tap 📱 Send my number below. I only pass on numbers sent with that button, "
        "so typed ones aren't shared. Tap Cancel if you'd rather not.",
        reply_markup=share_keyboard(),
    )


async def got_contact(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    c = update.message.contact
    other = ctx.user_data.pop("share_to", None)
    if not other or c.user_id != update.effective_user.id or not db.are_matched(update.effective_user.id, other):
        return await update.message.reply_text("That didn't work. Tap the share button on your match message again.", reply_markup=main_menu())
    await ctx.bot.send_contact(other, phone_number=c.phone_number, first_name=update.effective_user.first_name)
    await update.message.reply_text("Sent ✅", reply_markup=main_menu())


async def cancel_share(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.pop("share_to", None)
    await update.message.reply_text("OK, not shared.", reply_markup=main_menu())


# ---------- /post conversation ----------
def back_row(target: str):
    return [Btn("← Back", callback_data=f"b:{target}")]


def area_rows():
    rows = keyboard_rows(AREAS, "a", 2)
    rows.append([Btn("Other venue (type it)", callback_data="v:other")])
    return rows


async def post_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if update.effective_chat.type != "private":
        return await update.message.reply_text("DM me to post a match.")
    if not u.username:
        await update.message.reply_text("Set a Telegram username in Settings first so players can reach you.")
        return ConversationHandler.END
    if not await is_member(ctx, u.id):
        await update.message.reply_text(f"Join the community first: {INVITE_LINK}")
        return ConversationHandler.END
    if db.active_match_count(u.id, int(time.time())) >= MAX_ACTIVE_MATCHES:
        await update.message.reply_text(f"You already have {MAX_ACTIVE_MATCHES} active matches. Cancel one with /mymatches.")
        return ConversationHandler.END
    ctx.user_data["m"] = {}
    return await prompt_area(update, ctx)


async def prompt_area(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(update, "📍 Which area?", area_rows())
    return VENUE


async def pick_area(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    choice = update.callback_query.data.split(":")[1]
    if choice == "back":
        return await prompt_area(update, ctx)
    area = AREAS[int(choice)]
    rows = [[Btn(v["name"], callback_data=f"v:{i}")] for i, v in enumerate(VENUES) if v["area"] == area]
    rows.append([Btn("← Back", callback_data="a:back"), Btn("Other venue", callback_data="v:other")])
    await ask(update, f"📍 Which venue in {area}?", rows)
    return VENUE


async def pick_venue(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    choice = update.callback_query.data.split(":")[1]
    if choice == "other":
        await ask(update, "Type the venue name (no links).", [back_row("area")])
        return VENUE_OTHER
    v = VENUES[int(choice)]
    ctx.user_data["m"].update(venue_id=v["id"], venue_name=v["name"])
    return await prompt_date(update, ctx)


async def venue_other(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text, err = clean_text(update.message.text, 50)
    if err:
        await update.message.reply_text(err, reply_markup=Markup([back_row("area")]))
        return VENUE_OTHER
    ctx.user_data["m"].update(venue_id="other", venue_name=text)
    return await prompt_date(update, ctx)


async def prompt_date(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    today = datetime.now(SGT).date()
    days = [today + timedelta(days=i) for i in range(7)]
    rows = [[Btn(fmt_day(d), callback_data=f"d:{d.isoformat()}")] for d in days]
    rows.append(back_row("area"))
    await ask(update, "📅 Which day?", rows)
    return DATE


async def pick_date(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["m"]["date"] = update.callback_query.data.split(":")[1]
    return await prompt_time(update, ctx)


async def prompt_time(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(update, "🕖 What time does it start? e.g. 7pm, 5.30pm, 19:30", [back_row("date")])
    return TIME


async def got_time(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    opts = parse_time_options(update.message.text)
    if not opts:
        await update.message.reply_text("Couldn't read that. Try 7pm, 5.30pm or 19:30.", reply_markup=Markup([back_row("date")]))
        return TIME
    if len(opts) == 2:  # 7-11 with no am/pm: ask
        ctx.user_data["time_opts"] = opts
        await update.message.reply_text(
            "AM or PM?",
            reply_markup=Markup([[Btn(fmt_clock(o), callback_data=f"t:{i}") for i, o in enumerate(opts)], back_row("date")]),
        )
        return TIME
    return await set_time(update, ctx, opts[0])


async def pick_time_ampm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    opts = ctx.user_data.get("time_opts")
    if not opts:
        return await prompt_time(update, ctx)
    return await set_time(update, ctx, opts[int(update.callback_query.data.split(":")[1])])


async def set_time(update: Update, ctx: ContextTypes.DEFAULT_TYPE, hhmm: str):
    m = ctx.user_data["m"]
    ts = start_timestamp(m["date"], hhmm)
    if ts < time.time() + 30 * 60:
        if update.callback_query:
            await update.callback_query.answer()
            await update.callback_query.edit_message_text(
                "That's in the past (or under 30 min away). Try another time.", reply_markup=Markup([back_row("date")]))
        else:
            await update.message.reply_text("That's in the past (or under 30 min away). Try another time.", reply_markup=Markup([back_row("date")]))
        return TIME
    m["start_ts"] = ts
    return await prompt_duration(update, ctx)


async def prompt_duration(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = [[Btn(f"{d} min", callback_data=f"u:{d}") for d in cards.DURATIONS], back_row("time")]
    await ask(update, "⏱ How long is the game?", rows)
    return DURATION


async def pick_duration(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["m"]["duration_min"] = int(update.callback_query.data.split(":")[1])
    return await prompt_level(update, ctx)


async def prompt_level(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(update, "🏅 Level?", keyboard_rows(cards.LEVELS, "l") + [back_row("duration")])
    return LEVEL


async def pick_level(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["m"]["level"] = cards.LEVELS[int(update.callback_query.data.split(":")[1])]
    return await prompt_gender(update, ctx)


async def prompt_gender(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(update, "👥 Who is it open to?", keyboard_rows(cards.GENDERS, "g", 1) + [back_row("level")])
    return GENDER


async def pick_gender(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["m"]["gender"] = cards.GENDERS[int(update.callback_query.data.split(":")[1])]
    return await prompt_paid(update, ctx)


async def prompt_paid(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(update, "💲 Free or paid?", [[Btn("Free", callback_data="p:free"), Btn("Paid", callback_data="p:paid")], back_row("gender")])
    return PAID


async def pick_paid(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.callback_query.data.endswith("free"):
        ctx.user_data["m"]["price"] = None
        return await prompt_spots(update, ctx)
    return await prompt_price(update, ctx)


async def prompt_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(update, "How much per person, in SGD? e.g. 15", [back_row("paid")])
    return PRICE


async def got_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    price = parse_price(update.message.text)
    if not price:
        await update.message.reply_text("Enter a whole number between 1 and 200.", reply_markup=Markup([back_row("paid")]))
        return PRICE
    ctx.user_data["m"]["price"] = price
    return await prompt_spots(update, ctx)


async def prompt_spots(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(update, "How many players do you need?", [[Btn(str(n), callback_data=f"s:{n}") for n in (1, 2, 3)], back_row("paid")])
    return SPOTS


async def pick_spots(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["m"]["needed"] = int(update.callback_query.data.split(":")[1])
    m = ctx.user_data["m"]
    m.setdefault("match_type", cards.MATCH_TYPES[0])
    m.setdefault("balls", cards.BALLS[0])
    m["pay_when"] = (m.get("pay_when") or cards.PAY_WHEN[0]) if m.get("price") else None
    return await prompt_details(update, ctx)


def tick(label, on):
    return ("✓ " if on else "") + label


async def prompt_details(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    m = ctx.user_data["m"]
    rows = [
        [Btn(tick(t, m["match_type"] == t), callback_data=f"x:t{i}") for i, t in enumerate(cards.MATCH_TYPES)],
        [Btn(tick(t, m["balls"] == t), callback_data=f"x:b{i}") for i, t in enumerate(cards.BALLS)],
    ]
    if m.get("price"):
        rows.append([Btn(tick(t, m["pay_when"] == t), callback_data=f"x:p{i}") for i, t in enumerate(cards.PAY_WHEN)])
    rows.append([Btn("Next ➡️", callback_data="x:next")])
    rows.append(back_row("spots"))
    await ask(update, "🎯 Match details. Tap to change, then Next.", rows)
    return DETAILS


async def pick_details(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    code = update.callback_query.data.split(":")[1]
    m = ctx.user_data["m"]
    if code == "next":
        return await prompt_court(update, ctx)
    kind, i = code[0], int(code[1:])
    if kind == "t":
        m["match_type"] = cards.MATCH_TYPES[i]
    elif kind == "b":
        m["balls"] = cards.BALLS[i]
    elif kind == "p" and m.get("price"):
        m["pay_when"] = cards.PAY_WHEN[i]
    return await prompt_details(update, ctx)


async def prompt_court(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(
        update,
        "🏟 Court number? e.g. Court 3 (optional)",
        [[Btn("Skip", callback_data="k:skip")], back_row("details")],
    )
    return COURT


async def got_court(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        ctx.user_data["m"]["court"] = ""
    else:
        text, err = clean_text(update.message.text, 40)
        if err:
            await update.message.reply_text(err, reply_markup=Markup([[Btn("Skip", callback_data="k:skip")], back_row("details")]))
            return COURT
        ctx.user_data["m"]["court"] = text
    return await prompt_notes(update, ctx)


async def prompt_notes(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ask(
        update,
        "📝 Anything else players should know? (optional)\n"
        "e.g. court booked under my name, bring water, where to meet.\n\n"
        "No links, @handles or phone numbers please. I share contacts automatically when you approve a player.",
        [[Btn("Skip", callback_data="n:skip")], back_row("court")],
    )
    return NOTES


async def got_notes(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.callback_query:
        ctx.user_data["m"]["notes"] = None
    else:
        text, err = clean_text(update.message.text, 120)
        if err:
            await update.message.reply_text(err, reply_markup=Markup([back_row("court")]))
            return NOTES
        ctx.user_data["m"]["notes"] = text
    return await preview(update, ctx)


async def preview(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    m = ctx.user_data["m"]
    m.update(host_id=u.id, host_username=u.username, host_name=u.first_name, status="open")
    text = cards.render(m, m["needed"]) + "\n\nPost this to the community?"
    markup = Markup([
        [Btn("✅ Post", callback_data="c:yes"), Btn("✖ Cancel", callback_data="c:no")],
        [Btn("← Back", callback_data="b:notes"), Btn("↺ Start over", callback_data="b:area")],
    ])
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    else:
        await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    return CONFIRM


PROMPTS = {
    "area": prompt_area, "date": prompt_date, "time": prompt_time, "duration": prompt_duration,
    "level": prompt_level, "gender": prompt_gender, "paid": prompt_paid, "spots": prompt_spots,
    "details": prompt_details, "court": prompt_court, "notes": prompt_notes,
}


async def go_back(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    target = update.callback_query.data.split(":")[1]
    return await PROMPTS[target](update, ctx)


async def confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.data.endswith("no"):
        await q.edit_message_text("Cancelled.")
        return ConversationHandler.END
    m = ctx.user_data["m"]
    fields = {k: m.get(k) for k in (
        "host_id", "host_username", "host_name", "venue_id", "venue_name", "court",
        "start_ts", "level", "gender", "price", "needed", "notes",
        "duration_min", "match_type", "balls", "pay_when")}
    mid = db.create_match(**fields)
    row = db.get_match(mid)
    msg = await ctx.bot.send_message(
        GROUP_ID, cards.render(row, row["needed"]), parse_mode=ParseMode.HTML,
        reply_markup=card_markup(ctx, row, row["needed"]),
    )
    db.set_card(mid, msg.message_id)
    await q.edit_message_text("🎾 Posted! I'll DM you when someone requests to join.")
    return ConversationHandler.END


async def cancel_conv(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("Cancelled.")
    return ConversationHandler.END


# ---------- /mymatches ----------
async def mymatches(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    rows = db.host_matches(update.effective_user.id, int(time.time()))
    if not rows:
        return await update.message.reply_text("No active matches. /post to create one.")
    for m in rows:
        await update.message.reply_text(
            cards.render(m, db.spots_left(m["id"])), parse_mode=ParseMode.HTML,
            reply_markup=Markup([[Btn("❌ Cancel match", callback_data=f"cm:{m['id']}")]]),
        )


async def cancel_match(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    m = db.get_match(int(q.data.split(":")[1]))
    if not m or m["host_id"] != q.from_user.id:
        return await q.answer("Not allowed.", show_alert=True)
    db.set_status(m["id"], "cancelled")
    await q.answer("Cancelled")
    await q.edit_message_text("Match cancelled.")
    for j in db.approved_joins(m["id"]):
        try:
            await ctx.bot.send_message(j["user_id"], f"⚠️ The match at {m['venue_name']} was cancelled by the host.")
        except Exception:
            pass
    await refresh_card(ctx, m["id"])


async def expire_job(ctx: ContextTypes.DEFAULT_TYPE):
    """Unfilled matches whose start time has passed: remove the card. Filled matches stay visible."""
    for m in db.expired_open_matches(int(time.time())):
        db.set_status(m["id"], "expired")
        if not m["card_msg_id"]:
            continue
        try:
            await ctx.bot.delete_message(GROUP_ID, m["card_msg_id"])
        except Exception as e:  # too old or already gone: fall back to marking it ended
            log.warning("could not delete card %s: %s", m["id"], e)
            await refresh_card(ctx, m["id"])


# ---------- community: anti-bot gate + link blocking ----------
async def on_join_request(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    r = update.chat_join_request
    a, b = random.randint(2, 9), random.randint(2, 9)
    answer = a + b
    options = {answer}
    while len(options) < 4:
        options.add(max(2, answer + random.randint(-4, 4)))
    options = random.sample(sorted(options), 4)
    ctx.bot_data.setdefault("captcha", {})[r.from_user.id] = {"answer": answer, "chat": r.chat.id, "tries": 0}
    await ctx.bot.send_message(
        r.user_chat_id,
        f"Welcome to the community! {RULES}\nTo prove you're human and agree to the rules: what is {a} + {b}?",
        reply_markup=Markup([[Btn(str(o), callback_data=f"cap:{o}") for o in options]]),
    )


async def on_captcha(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    state = ctx.bot_data.get("captcha", {}).get(q.from_user.id)
    if not state:
        return await q.answer("Request expired. Ask to join again.", show_alert=True)
    if int(q.data.split(":")[1]) == state["answer"]:
        await ctx.bot.approve_chat_join_request(state["chat"], q.from_user.id)
        ctx.bot_data["captcha"].pop(q.from_user.id, None)
        # A link, not a callback: the bot can't message someone who hasn't pressed Start yet.
        await q.edit_message_text(
            "✅ You're in! Tap Find a game to see open matches. The pinned message in the group explains the rest.",
            reply_markup=Markup([[Btn("🔎 Find a game", url=f"https://t.me/{ctx.bot.username}?start=matches")]]),
        )
    else:
        state["tries"] += 1
        if state["tries"] >= 2:
            await ctx.bot.decline_chat_join_request(state["chat"], q.from_user.id)
            ctx.bot_data["captcha"].pop(q.from_user.id, None)
            await q.edit_message_text("Sorry, that didn't work. Request declined.")
        else:
            await q.answer("Wrong answer, try once more.", show_alert=True)


async def moderate(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg or not msg.from_user or msg.from_user.id == ctx.bot.id:
        return
    text = msg.text or msg.caption or ""
    ents = list(msg.entities or []) + list(msg.caption_entities or [])
    bad = (
        contains_link(text, allow_mentions=True)
        or any(e.type in ("url", "text_link", "email", "phone_number") for e in ents)
        or msg.forward_origin is not None
    )
    if not bad:
        return
    cm = await ctx.bot.get_chat_member(GROUP_ID, msg.from_user.id)
    if cm.status in ("administrator", "creator"):
        return
    await msg.delete()
    strikes = ctx.bot_data.setdefault("strikes", {})
    strikes[msg.from_user.id] = strikes.get(msg.from_user.id, 0) + 1
    if strikes[msg.from_user.id] >= 3:
        await ctx.bot.restrict_chat_member(
            GROUP_ID, msg.from_user.id, ChatPermissions(can_send_messages=False),
            until_date=datetime.now() + timedelta(hours=24),
        )
        strikes[msg.from_user.id] = 0
    else:
        note = await ctx.bot.send_message(
            GROUP_ID, f"{msg.from_user.first_name}, links, forwards and contact details aren't allowed here. "
            "Use /post in my DMs to share a match.")
        ctx.job_queue.run_once(lambda c: note.delete(), 20)


async def newlink(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Admins only: the bot creates a join-request invite link, so the link preview names the bot, not a person."""
    cm = await ctx.bot.get_chat_member(GROUP_ID, update.effective_user.id)
    if cm.status not in ("administrator", "creator"):
        return await update.message.reply_text("Admins only.")
    link = await ctx.bot.create_chat_invite_link(GROUP_ID, name="Public join link", creates_join_request=True)
    await update.message.reply_text(
        f"New join link (created by the bot, new members need approval):\n{link.invite_link}\n\n"
        "Share this one. Put it in .env as COMMUNITY_INVITE_LINK, and revoke old links you no longer use."
    )


async def pinguide(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Admins only: posts the welcome guide in the group and pins it."""
    cm = await ctx.bot.get_chat_member(GROUP_ID, update.effective_user.id)
    if cm.status not in ("administrator", "creator"):
        return await update.message.reply_text("Admins only.")
    msg = await ctx.bot.send_message(
        GROUP_ID, guides.GROUP_PIN, parse_mode=ParseMode.HTML, disable_web_page_preview=True,
        reply_markup=Markup([[Btn("🤖 Open the bot", url=f"https://t.me/{ctx.bot.username}")]]),
    )
    try:
        await ctx.bot.pin_chat_message(GROUP_ID, msg.message_id, disable_notification=True)
        await update.message.reply_text("Guide posted and pinned in the group.")
    except Exception as e:
        log.warning("pin failed: %s", e)
        await update.message.reply_text(
            "Guide posted, but I couldn't pin it. Give me the 'Pin messages' admin right, or pin it by hand."
        )


# ---------- /stats (ADMIN_IDS only): aggregate counts, never names, usernames or ids ----------
STATS_TAG_ROWS = 20  # /start tags listed; the rest are summed into "+N more"


def window_start(now_ts: int, days: int) -> datetime:
    """Midnight, Singapore time, at the start of the last `days` days (today included)."""
    today = datetime.fromtimestamp(now_ts, SGT).date()
    return datetime.combine(today - timedelta(days=days - 1), datetime.min.time(), tzinfo=SGT)


def stats_row(n7, n30, label: str) -> str:
    return f"{n7:>4} {n30:>4}  {label}".rstrip()


async def email_row(since7: datetime, since30: datetime) -> tuple[str, int | None]:
    if not players.enabled:
        return stats_row("-", "-", "emails: not connected"), None
    try:
        n7, n30, total = await asyncio.to_thread(players.email_counts, since7, since30)
    except Exception as e:
        log.warning("players: could not count emails: %s", type(e).__name__)
        return stats_row("?", "?", "emails: Neon unavailable"), None
    return stats_row(n7, n30, "emails"), total


async def build_stats(now_ts: int) -> str:
    since7, since30 = window_start(now_ts, 7), window_start(now_ts, 30)
    a7, a30 = db.activity_since(int(since7.timestamp())), db.activity_since(int(since30.timestamp()))
    rows = [stats_row("7d", "30d", "")]
    for key, label in (("games", "games posted"), ("requests", "join requests"),
                       ("approved", "approved"), ("new_players", "new players")):
        rows.append(stats_row(a7[key], a30[key], label))
    emails, on_file = await email_row(since7, since30)
    rows.append(emails)
    notes = ["Approved: requests made in the period that a host approved. "
             "New players: first game posted or join request in the period."]
    if on_file is not None:
        notes.append(f"Emails: players first seen in the period who gave one. {on_file} on file in total.")

    t7, t30 = db.start_counts_since(since7.date().isoformat()), db.start_counts_since(since30.date().isoformat())
    tags = sorted(t30, key=lambda t: (-t30[t], -t7.get(t, 0), t))
    if tags:
        links = [stats_row("7d", "30d", "")] + [stats_row(t7.get(t, 0), t30[t], esc(t)) for t in tags[:STATS_TAG_ROWS]]
        if len(tags) > STATS_TAG_ROWS:
            links.append(f"+{len(tags) - STATS_TAG_ROWS} more")
        links_text = "<pre>" + "\n".join(links) + "</pre>"
    else:
        links_text = "No /start links counted yet."
    return (
        "📊 <b>Bot stats</b>\nLast 7 and 30 days, Singapore time, today included.\n\n"
        + "<pre>" + "\n".join(rows) + "</pre>\n" + "\n".join(notes)
        + "\n\n<b>/start links</b> (opens per tag)\n" + links_text
    )


async def stats_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Admins only. main() routes /stats here only for ADMIN_IDS; anyone else gets an unknown command's silence."""
    if update.effective_user.id not in ADMIN_IDS:
        return
    await update.message.reply_text(await build_stats(int(time.time())), parse_mode=ParseMode.HTML)


async def post_init(app: Application):
    """Sets the bot's command menu and start-screen text so you don't need BotFather for these."""
    try:
        await app.bot.set_my_commands(guides.COMMANDS)
        await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        await app.bot.set_my_description(guides.BOT_DESCRIPTION)
        await app.bot.set_my_short_description(guides.BOT_SHORT_DESCRIPTION)
    except Exception as e:
        log.warning("could not set bot profile text: %s", e)


def main():
    if not TOKEN or not GROUP_ID:
        raise SystemExit("Set BOT_TOKEN and GROUP_ID (see .env.example)")
    app = Application.builder().token(TOKEN).post_init(post_init).build()

    back = CallbackQueryHandler(go_back, pattern=r"^b:")
    menu_texts = filters.Regex("^(" + "|".join(re.escape(t) for t in (MENU_FIND, MENU_POST, MENU_MY, MENU_HELP)) + ")$")
    text_input = filters.TEXT & ~filters.COMMAND & ~menu_texts
    private = filters.ChatType.PRIVATE
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("post", post_start, private),
            MessageHandler(filters.Regex("^" + re.escape(MENU_POST) + "$") & private, post_start),
        ],
        states={
            VENUE: [back, CallbackQueryHandler(pick_area, pattern=r"^a:"), CallbackQueryHandler(pick_venue, pattern=r"^v:")],
            VENUE_OTHER: [back, MessageHandler(text_input, venue_other)],
            DATE: [back, CallbackQueryHandler(pick_date, pattern=r"^d:")],
            TIME: [back, CallbackQueryHandler(pick_time_ampm, pattern=r"^t:"), MessageHandler(text_input, got_time)],
            DURATION: [back, CallbackQueryHandler(pick_duration, pattern=r"^u:")],
            LEVEL: [back, CallbackQueryHandler(pick_level, pattern=r"^l:")],
            GENDER: [back, CallbackQueryHandler(pick_gender, pattern=r"^g:")],
            PAID: [back, CallbackQueryHandler(pick_paid, pattern=r"^p:")],
            PRICE: [back, MessageHandler(text_input, got_price)],
            SPOTS: [back, CallbackQueryHandler(pick_spots, pattern=r"^s:")],
            DETAILS: [back, CallbackQueryHandler(pick_details, pattern=r"^x:")],
            COURT: [back, CallbackQueryHandler(got_court, pattern=r"^k:"), MessageHandler(text_input, got_court)],
            NOTES: [
                back,
                CallbackQueryHandler(got_notes, pattern=r"^n:"),
                MessageHandler(text_input, got_notes),
            ],
            CONFIRM: [back, CallbackQueryHandler(confirm, pattern=r"^c:")],
        },
        fallbacks=[CommandHandler("cancel", cancel_conv)],
        conversation_timeout=15 * 60,
        allow_reentry=True,
    )
    app.add_handler(ChatJoinRequestHandler(on_join_request, chat_id=GROUP_ID))
    app.add_handler(CallbackQueryHandler(on_captcha, pattern=r"^cap:"))
    app.add_handler(CommandHandler("newlink", newlink, filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("pinguide", pinguide, filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CommandHandler("mymatches", mymatches, private))
    app.add_handler(MessageHandler(filters.Regex("^" + re.escape(MENU_MY) + "$") & private, mymatches))
    app.add_handler(MessageHandler(filters.Regex("^" + re.escape(MENU_HELP) + "$") & private, help_cmd))
    app.add_handler(CommandHandler("matches", find_games, private))
    app.add_handler(MessageHandler(filters.Regex("^" + re.escape(MENU_FIND) + "$") & private, find_games))
    app.add_handler(CallbackQueryHandler(request_from_list, pattern=r"^rq:"))
    app.add_handler(CallbackQueryHandler(host_decision, pattern=r"^(ap|dc):"))
    app.add_handler(CallbackQueryHandler(share_number_start, pattern=r"^ph:"))
    app.add_handler(MessageHandler(filters.CONTACT & private, got_contact))
    app.add_handler(MessageHandler(filters.Regex("^Cancel$") & private, cancel_share))
    app.add_handler(CallbackQueryHandler(cancel_match, pattern=r"^cm:"))
    app.add_handler(CommandHandler("newsletter", newsletter_cmd, private))
    app.add_handler(CommandHandler("skip", skip_email, private))
    app.add_handler(CommandHandler("stats", stats_cmd, private & filters.User(user_id=ADMIN_IDS)))
    # Last in group 0, so /post answers, menu buttons and Cancel are matched first.
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & private, on_text))
    app.add_handler(MessageHandler(filters.Chat(GROUP_ID) & ~filters.COMMAND, moderate), group=1)
    app.job_queue.run_repeating(expire_job, interval=300, first=30)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
