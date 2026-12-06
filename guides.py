"""User-facing guide texts. Edit freely: the bot sends these as-is (Telegram HTML)."""

# In BOT_START, the bot puts ": <the group's invite link>" here (COMMUNITY_INVITE_LINK), or nothing if it isn't set.
INVITE_LINK_SLOT = "{invite_link}"

BOT_START = """👋 <b>Welcome to The Fourth Wall</b>: never play a player short.

<b>First, join the community group</b>
You must be in it to post or join{invite_link}

<b>Looking for a game?</b>
1. Tap <b>🔎 Find a game</b> below (or send /matches) to see open games. They're also posted as cards in the group
2. Tap <b>Request to join</b> on the one you want. From a group card it opens this chat; press Start once
3. The host gets your request. If they approve, I message you the match details and the host's Telegram contact, and the host gets yours

<b>Need a 4th?</b>
1. Book your court first (Playtomic or the venue's own booking)
2. Send /post here
3. Pick the area, venue, day, start time and how long (60, 90 or 120 min), then level, who it's open to, free or paid, and how many players. Next choose friendly or ranked, who brings balls, and when to pay. Court number and notes are optional
4. Tap <b>Post</b>. Your match appears in the group
5. I'll DM you each request. Tap Approve or Decline

<b>Handy commands</b>
/matches: see open games
/post: post a match
/mymatches: see or cancel your matches
/newsletter: get The Fourth Wall newsletter by email
/help: show this guide

<b>Good to know</b>
• No links, @handles or phone numbers in match details. Telegram contacts are swapped after approval, and you can choose to share your number too
• Pick the level that really fits. If unsure, go lower
• Can't make it? Cancel in /mymatches so the spot reopens for others"""

GROUP_PIN = """🎾 <b>Welcome to The Fourth Wall | Padel SG</b>
Never play a player short.

<b>How it works</b>
1. <b>Find a game:</b> match cards appear here, or open the bot and tap 🔎 Find a game. Tap <b>Request to join</b>, then press Start in the bot (one time only)
2. <b>Need a 4th?</b> Open the bot, send /post, answer a few quick questions, and your match is posted here
3. <b>Chat:</b> ask questions, find regular partners, share tips

<b>Match cards show</b>
📍 venue and court · 🕖 day, time and length · 🏅 level (Bronze, Silver, Gold) · 👥 who it's open to · friendly or ranked · 💲 free or paid and when to pay · 🎾 who brings balls · spots left

<b>House rules</b>
• No links, ads or promos. They're deleted automatically (3 strikes = 24h mute)
• Don't post phone numbers here. The bot shares contacts after a host approves
• Show up, or cancel in the bot so someone else can take the spot
• Cards for games that start without filling up are removed automatically
• Be honest about your level and be kind to beginners"""

ASK_EMAIL = """📬 <b>Optional: The Fourth Wall newsletter</b>
Club rankings, racket reviews and court news from around Asia, by email.

Send your email address to sign up, or tap /skip. I only use it for the newsletter, and every issue has an unsubscribe link. <a href="https://thefourthwallpadel.pages.dev/privacy/">Privacy notice</a>"""

BOT_SHORT_DESCRIPTION ="Find a 4th for padel and pickleball in Singapore."

BOT_DESCRIPTION = (
    "Never play a player short. Request to join open padel and pickleball matches, "
    "or post your own and approve who joins. Press Start to begin."
)

COMMANDS = [
    ("matches", "Find a game"),
    ("post", "Post a match"),
    ("mymatches", "See or cancel your matches"),
    ("newsletter", "Get our newsletter by email"),
    ("help", "How to use this bot"),
]
