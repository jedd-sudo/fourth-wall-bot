"""SQLite storage. No ORM, no server: one file."""
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  host_id INTEGER NOT NULL,
  host_username TEXT NOT NULL,
  host_name TEXT NOT NULL,
  venue_id TEXT NOT NULL,
  venue_name TEXT NOT NULL,
  court TEXT NOT NULL,
  start_ts INTEGER NOT NULL,
  level TEXT NOT NULL,
  gender TEXT NOT NULL,
  price INTEGER,              -- NULL = free
  needed INTEGER NOT NULL,
  notes TEXT,
  duration_min INTEGER,        -- 60 | 90 | 120
  match_type TEXT,             -- Friendly | Ranked
  balls TEXT,
  pay_when TEXT,              -- only when price is set
  status TEXT NOT NULL DEFAULT 'open',   -- open | full | cancelled | expired
  card_msg_id INTEGER,
  created_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS joins (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  match_id INTEGER NOT NULL REFERENCES matches(id),
  user_id INTEGER NOT NULL,
  username TEXT,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', -- pending | approved | declined
  created_ts INTEGER NOT NULL,
  UNIQUE(match_id, user_id)
);
"""


class DB:
    def __init__(self, path: str = "need4th.db"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self):
        """Adds columns introduced after the first release to an existing database."""
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(matches)")}
        for col, typ in (("duration_min", "INTEGER"), ("match_type", "TEXT"), ("balls", "TEXT"), ("pay_when", "TEXT")):
            if col not in have:
                self.conn.execute(f"ALTER TABLE matches ADD COLUMN {col} {typ}")
        self.conn.commit()

    # matches
    def create_match(self, **f) -> int:
        for k in ("notes", "duration_min", "match_type", "balls", "pay_when"):
            f.setdefault(k, None)
        cur = self.conn.execute(
            """INSERT INTO matches (host_id, host_username, host_name, venue_id, venue_name,
               court, start_ts, level, gender, price, needed, notes,
               duration_min, match_type, balls, pay_when, created_ts)
               VALUES (:host_id,:host_username,:host_name,:venue_id,:venue_name,:court,
               :start_ts,:level,:gender,:price,:needed,:notes,
               :duration_min,:match_type,:balls,:pay_when,:created_ts)""",
            {**f, "created_ts": int(time.time())},
        )
        self.conn.commit()
        return cur.lastrowid

    def get_match(self, mid: int):
        return self.conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()

    def set_card(self, mid: int, msg_id: int):
        self.conn.execute("UPDATE matches SET card_msg_id=? WHERE id=?", (msg_id, mid))
        self.conn.commit()

    def set_status(self, mid: int, status: str):
        self.conn.execute("UPDATE matches SET status=? WHERE id=?", (status, mid))
        self.conn.commit()

    def expired_open_matches(self, now: int):
        """Matches that started without filling up. Full matches are left alone on purpose."""
        return self.conn.execute(
            "SELECT * FROM matches WHERE status='open' AND start_ts < ?", (now,)
        ).fetchall()

    def host_matches(self, host_id: int, now: int):
        return self.conn.execute(
            "SELECT * FROM matches WHERE host_id=? AND status IN ('open','full') AND start_ts>=? ORDER BY start_ts",
            (host_id, now),
        ).fetchall()

    def active_match_count(self, host_id: int, now: int) -> int:
        return len(self.host_matches(host_id, now))

    def open_matches(self, now: int, exclude_host: int | None = None, limit: int = 5):
        """Open games that haven't started yet, soonest first, skipping exclude_host's own."""
        return self.conn.execute(
            "SELECT * FROM matches WHERE status='open' AND start_ts>=? AND host_id IS NOT ? ORDER BY start_ts LIMIT ?",
            (now, exclude_host, limit),
        ).fetchall()

    # joins
    def add_join(self, match_id: int, user_id: int, username: str | None, name: str):
        """Returns join id, or None if this user already requested."""
        try:
            cur = self.conn.execute(
                "INSERT INTO joins (match_id,user_id,username,name,created_ts) VALUES (?,?,?,?,?)",
                (match_id, user_id, username, name, int(time.time())),
            )
            self.conn.commit()
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def get_join(self, jid: int):
        return self.conn.execute("SELECT * FROM joins WHERE id=?", (jid,)).fetchone()

    def set_join_status(self, jid: int, status: str):
        self.conn.execute("UPDATE joins SET status=? WHERE id=?", (status, jid))
        self.conn.commit()

    def approved_joins(self, match_id: int):
        return self.conn.execute(
            "SELECT * FROM joins WHERE match_id=? AND status='approved'", (match_id,)
        ).fetchall()

    def are_matched(self, a: int, b: int) -> bool:
        """True if one of them hosted a match the other was approved into."""
        return self.conn.execute(
            """SELECT 1 FROM joins j JOIN matches m ON m.id=j.match_id
               WHERE j.status='approved' AND ((m.host_id=? AND j.user_id=?) OR (m.host_id=? AND j.user_id=?))
               LIMIT 1""", (a, b, b, a),
        ).fetchone() is not None

    def spots_left(self, match_id: int) -> int:
        m = self.get_match(match_id)
        return m["needed"] - len(self.approved_joins(match_id))

    def pending_count_for_user(self, user_id: int) -> int:
        return self.conn.execute(
            """SELECT COUNT(*) FROM joins j JOIN matches m ON m.id=j.match_id
               WHERE j.user_id=? AND j.status='pending' AND m.status='open'""",
            (user_id,),
        ).fetchone()[0]
