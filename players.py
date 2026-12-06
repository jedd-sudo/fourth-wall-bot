"""Player profiles in Neon Postgres (the `players` table), used for the optional newsletter email.

Optional: with no DATABASE_URL set, the bot skips the email step and runs as before.
Each call opens its own short connection, because Neon closes idle ones when its compute sleeps.
The methods block, so call them with asyncio.to_thread from the bot.
"""

ASK_EMAIL = "ASK_EMAIL"  # onboarding_step while the email question is open
DONE = "DONE"  # answered: email saved, or skipped (email stays NULL)

# Records the player and opens the email step, unless they've already answered it.
SQL_OPEN_EMAIL_STEP = """
INSERT INTO players (telegram_id, username, first_name, onboarding_step)
VALUES (%(id)s, %(username)s, %(first_name)s, 'ASK_EMAIL')
ON CONFLICT (telegram_id) DO UPDATE SET
    username = EXCLUDED.username,
    first_name = EXCLUDED.first_name,
    onboarding_step = CASE
        WHEN players.onboarding_step = 'DONE' OR players.email IS NOT NULL THEN 'DONE'
        ELSE 'ASK_EMAIL'
    END,
    updated_at = now()
RETURNING onboarding_step
"""

SQL_SAVE_EMAIL = """
INSERT INTO players (telegram_id, username, first_name, email, onboarding_step)
VALUES (%(id)s, %(username)s, %(first_name)s, %(email)s, 'DONE')
ON CONFLICT (telegram_id) DO UPDATE SET
    username = EXCLUDED.username,
    first_name = EXCLUDED.first_name,
    email = EXCLUDED.email,
    onboarding_step = 'DONE',
    updated_at = now()
"""

SQL_SKIP_EMAIL = """
INSERT INTO players (telegram_id, username, first_name, onboarding_step)
VALUES (%(id)s, %(username)s, %(first_name)s, 'DONE')
ON CONFLICT (telegram_id) DO UPDATE SET
    username = EXCLUDED.username,
    first_name = EXCLUDED.first_name,
    onboarding_step = 'DONE',
    updated_at = now()
"""


# For /stats: counts only. The table has no "email given at" column, so the windows go by when the
# player first opened the bot (created_at); the last number is every email on file.
SQL_EMAIL_COUNTS = """
SELECT
    count(*) FILTER (WHERE email IS NOT NULL AND created_at >= %(since7)s),
    count(*) FILTER (WHERE email IS NOT NULL AND created_at >= %(since30)s),
    count(*) FILTER (WHERE email IS NOT NULL)
FROM players
"""


class Players:
    def __init__(self, url: str | None):
        self.url = (url or "").strip() or None

    @property
    def enabled(self) -> bool:
        return self.url is not None

    def _run(self, sql: str, params: dict, fetch: bool = False):
        import psycopg  # only needed once DATABASE_URL is set

        with psycopg.connect(self.url, connect_timeout=10) as conn:  # commits on success
            cur = conn.execute(sql, params)
            return cur.fetchone() if fetch else None

    def open_email_step(self, telegram_id: int, username: str | None, first_name: str | None) -> bool:
        """Saves the player. True if they haven't given an email or skipped yet, so the bot should ask."""
        row = self._run(SQL_OPEN_EMAIL_STEP, {"id": telegram_id, "username": username, "first_name": first_name}, fetch=True)
        return row[0] == ASK_EMAIL

    def save_email(self, telegram_id: int, username: str | None, first_name: str | None, email: str) -> None:
        self._run(SQL_SAVE_EMAIL, {"id": telegram_id, "username": username, "first_name": first_name, "email": email})

    def skip_email(self, telegram_id: int, username: str | None, first_name: str | None) -> None:
        self._run(SQL_SKIP_EMAIL, {"id": telegram_id, "username": username, "first_name": first_name})

    def email_counts(self, since7, since30) -> tuple[int, int, int]:
        """(emails from players first seen since since7, ... since since30, all emails on file)."""
        row = self._run(SQL_EMAIL_COUNTS, {"since7": since7, "since30": since30}, fetch=True)
        return tuple(int(n) for n in row)
