# need-a-4th

An open-source Telegram bot for finding a 4th player for padel and pickleball in Singapore.
Works with any booking platform (Playtomic, Book&Go, Syltek, ...) because it never touches them.

## How it works

1. Hosts DM the bot, `/post`, and fill a fixed template: venue, day, time, level (Bronze/Silver/Gold),
   open/male only/female only, free or paid, players needed, court details.
2. The bot posts a card in the community group. No free-form links, @handles, emails or phone numbers are accepted in any field.
3. Players tap **Request to join** on a card, or tap **🔎 Find a game** (`/matches`) in the bot to see open games. The host approves or declines in DM.
4. On approval, the player gets the host's Telegram username and the match details. Contacts are never public.

## Community safety

- Group is private with **Approve new members** on. New joiners get a button captcha plus the rules by DM before the bot admits them.
- Bot deletes links, forwards, emails and phone numbers from non-admins. Three strikes means a 24h mute.
- Only community members can post or request matches. Limits: 3 active matches per host, 5 pending requests per player.

## Setup

1. Create a bot with @BotFather. Turn **Group Privacy** off (Bot Settings → Group Privacy).
2. Create a private group. Turn on **Approve new members** (Group → Edit → Group Type → Join requests).
3. Add the bot as admin with: delete messages, restrict members, invite users, manage join requests.
4. `cp .env.example .env`, fill it in, then:

```bash
pip install -r requirements.txt
python bot.py   # use python3 / pip3 on Mac
```

Run tests: `pytest`

## Deploy online (Railway, Fly.io, Render, any Docker host)

1. Push this folder to a private GitHub repo (`.env` is git-ignored; never commit your token).
2. Create a project from the repo. The included `Dockerfile` is detected automatically.
3. Set environment variables: `BOT_TOKEN` (or `TELEGRAM_BOT_TOKEN`), `GROUP_ID`, `COMMUNITY_INVITE_LINK`, and optionally `ADMIN_IDS` for `/stats`. If a `/data` folder exists the bot stores its database there automatically; otherwise set `DB_PATH`.
4. Add a persistent volume mounted at `/data`.
5. Run a single instance only (polling bots must not run twice with the same token).

## Newsletter sign-up (optional)

After `/start`, the bot asks for an email once per player. Players can answer, tap `/skip`, or sign up later with `/newsletter`.

- Emails are saved to the `players` table in Neon Postgres, keyed by Telegram id. The `onboarding_step` column is `ASK_EMAIL` until they answer and `DONE` after (a skip leaves `email` empty).
- New emails are then added to Beehiiv through its subscriptions API, which the free plan includes. Your publication's double opt-in setting applies.
- Set `DATABASE_URL` to turn the step on. Add `BEEHIIV_API_KEY` and `BEEHIIV_PUBLICATION_ID` to send emails to Beehiiv as well. Without them, emails are only saved to Neon.
- If Neon is unreachable, `/start` still works and the question is skipped. If Beehiiv rejects an email, the bot logs the HTTP status (never the address) and the email stays in Neon.
- A link whose tag ends in `-nl` (e.g. `t.me/<bot>?start=web-nl`) asks for the email straight away, even if the player skipped the question before. Someone who has never answered sees the guide first, as on any first `/start`.

## Links from the website and Instagram

Links like `t.me/<bot>?start=web-home-top` carry a tag. On each `/start` with a tag, the bot adds 1 to that tag's count for the day (Singapore date) in the `start_counts` table. It stores only the day, the tag and the count: no Telegram id or name, and tags are never logged.

- Tags are cleaned the same way as on the website: lower case, anything outside `a-z 0-9 _ -` becomes `-`, 64 characters at most.
- `join_<id>` (match cards) and `matches` (captcha welcome) are the bot's own links. They work as before and aren't counted.
- After 200 different tags in one day, new ones are counted together as `(other)`.

## /stats (admins only)

Set `ADMIN_IDS` to a comma-separated list of Telegram user ids. Those people can send `/stats` in a DM with the bot for counts over the last 7 and 30 days: games posted, join requests, approvals, new players, newsletter emails (from Neon, if `DATABASE_URL` is set) and `/start` opens by tag. It shows totals only, never names, usernames, emails or ids. For anyone else `/stats` gets no reply, like any unknown command.

## Adding venues

Edit `venues.json` and open a PR. `booking_url` must be the venue's own public booking page (optional).
Players can also type an "Other venue" name.

## Roadmap ideas

- Pickleball/padel sport field and DUPR/Playtomic level display
- Web page of open matches (read-only) with share links
- Venue dashboards and featured listings
- Reminders 2 hours before a match; no-show tracking
- Playtomic Manager API integration for venues that opt in (read-only availability)

## Licence

MIT
