"""User-facing guide texts. Edit freely: the bot sends these as-is (Telegram HTML)."""

BOT_START = """👋 <b>Welcome to Fourth Wall</b>: never play a player short.

<b>Looking for a game?</b>
1. Watch the group for match cards
2. Tap <b>Request to join</b> on a card (it opens this chat; press Start once)
3. The host gets your request. If they approve, I message you the court details and the host's Telegram

<b>Need a 4th?</b>
1. Book your court first (Playtomic or the venue's own booking)
2. Send /post here
3. Pick the area, venue, day and time, then level, who it's open to, free or paid, how many players, and your court details
4. Tap <b>Post</b>. Your match appears in the group
5. I'll DM you each request. Tap Approve or Decline

<b>Handy commands</b>
/post: post a match
/mymatches: see or cancel your matches
/help: show this guide

<b>Good to know</b>
• You must be in the community group to post or join
• No links, @handles or phone numbers in match details. Contacts are shared only after approval
• Pick the level that really fits. If unsure, go lower
• Can't make it? Cancel in /mymatches so the spot reopens for others"""

GROUP_PIN = """🎾 <b>Welcome to Fourth Wall | Padel SG</b>
Never play a player short.

<b>How it works</b>
1. <b>Find a game:</b> match cards appear here. Tap <b>Request to join</b>, then press Start in the bot (one time only)
2. <b>Need a 4th?</b> Open the bot, send /post, answer a few quick questions, and your match is posted here
3. <b>Chat:</b> ask questions, find regular partners, share tips

<b>Match cards show</b>
📍 venue and court · 🕖 day and time · 🏅 level (Bronze, Silver, Gold) · 👥 who it's open to · 💲 free or paid · spots left

<b>House rules</b>
• No links, ads or promos. They're deleted automatically (3 strikes = 24h mute)
• Don't post phone numbers here. The bot shares contacts after a host approves
• Show up, or cancel in the bot so someone else can take the spot
• Be honest about your level and be kind to beginners"""

BOT_SHORT_DESCRIPTION = "Find a 4th for padel and pickleball in Singapore."

BOT_DESCRIPTION = (
    "Never play a player short. Request to join open padel and pickleball matches, "
    "or post your own and approve who joins. Press Start to begin."
)

COMMANDS = [
    ("post", "Post a match"),
    ("mymatches", "See or cancel your matches"),
    ("help", "How to use this bot"),
]
