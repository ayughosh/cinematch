"""Comfort films: films you keep coming back to.

A film becomes a comfort film from several signals added together, not just
"watched 3 times":

  signal                                    points each
  ----------------------------------------  -----------
  marked as watched                          3
  "went with it" (clicked Where to watch)    2
  opened its plot / poster to look inside    1
  came up when you talked to Melissa         1

At COMFORT_POINTS it joins the list. You can also add or remove a film
yourself (on the page or by asking Melissa); that always wins.
Every film on the list says why it's there.
"""
import logging

from app.database_utils import get_db_connection

POINTS = {"watch": 3, "pick": 2, "open": 1, "mention": 1}
COMFORT_POINTS = 6
KINDS = ("pick", "open", "mention")  # counted in film_signals; watches live in watched_movies

SCHEMA = """
CREATE TABLE IF NOT EXISTS film_signals (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    movie_id   INTEGER NOT NULL,
    title      TEXT,
    picks      INTEGER NOT NULL DEFAULT 0,
    opens      INTEGER NOT NULL DEFAULT 0,
    mentions   INTEGER NOT NULL DEFAULT 0,
    manual     TEXT CHECK (manual IN ('added', 'removed')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, movie_id)
);
"""
_schema_ready = False


def _conn():
    """A connection with film_signals guaranteed to exist (older databases predate it)."""
    global _schema_ready
    conn = get_db_connection()
    if not _schema_ready:
        with conn.cursor() as cur:
            cur.execute(SCHEMA)
        conn.commit()
        _schema_ready = True
    return conn


def score(watches=0, picks=0, opens=0, mentions=0):
    return (watches * POINTS["watch"] + picks * POINTS["pick"]
            + opens * POINTS["open"] + mentions * POINTS["mention"])


def reasons(watches=0, picks=0, opens=0, mentions=0, manual=None):
    """Plain-language reasons, e.g. ["You added it", "Watched 2×", "Opened 3×"]."""
    out = []
    if manual == "added":
        out.append("You added it")
    if manual == "removed":
        out.append("You removed it")
    for n, label in ((watches, "Watched"), (picks, "Went with it"), (opens, "Opened"), (mentions, "Came up in chat")):
        if n:
            out.append(f"{label} {n}×")
    return out


def is_comfort(points, manual):
    if manual:
        return manual == "added"
    return points >= COMFORT_POINTS


def record(user_id, movie_id, title, kind):
    """Count one signal. Never raises: a tracking hiccup must not break a page or a chat."""
    if not user_id or not movie_id or kind not in KINDS:
        return
    column = {"pick": "picks", "open": "opens", "mention": "mentions"}[kind]
    try:
        conn = _conn()
        with conn.cursor() as cur:
            cur.execute(
                f"""INSERT INTO film_signals (user_id, movie_id, title, {column}) VALUES (%s, %s, %s, 1)
                    ON CONFLICT (user_id, movie_id) DO UPDATE
                    SET {column} = film_signals.{column} + 1, updated_at = NOW(),
                        title = COALESCE(EXCLUDED.title, film_signals.title)""",
                (user_id, int(movie_id), title),
            )
        conn.commit()
        conn.close()
    except Exception as e:  # noqa: BLE001
        logging.warning("comfort.record failed: %s", e)


def set_manual(user_id, movie_id, title, state):
    """state: 'added', 'removed', or None (back to automatic)."""
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO film_signals (user_id, movie_id, title, manual) VALUES (%s, %s, %s, %s)
               ON CONFLICT (user_id, movie_id) DO UPDATE
               SET manual = EXCLUDED.manual, updated_at = NOW(),
                   title = COALESCE(EXCLUDED.title, film_signals.title)""",
            (user_id, int(movie_id), title, state),
        )
    conn.commit()
    conn.close()


def films(user_id):
    """Every film with any signal, best first:
    [{movie_id, title, points, reasons, manual, comfort, watches, picks, opens, mentions}]"""
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            """SELECT COALESCE(s.movie_id, w.movie_id), COALESCE(s.title, w.movie_title),
                      COALESCE(w.watch_count, 0), COALESCE(s.picks, 0), COALESCE(s.opens, 0),
                      COALESCE(s.mentions, 0), s.manual
               FROM (SELECT * FROM film_signals WHERE user_id = %s) s
               FULL OUTER JOIN (SELECT * FROM watched_movies WHERE user_id = %s) w
                 ON s.movie_id = w.movie_id""",
            (user_id, user_id),
        )
        rows = cur.fetchall()
    conn.close()
    out = []
    for movie_id, title, watches, picks, opens, mentions, manual in rows:
        counts = dict(watches=watches, picks=picks, opens=opens, mentions=mentions)
        points = score(**counts)
        out.append({"movie_id": movie_id, "title": title, "points": points, "manual": manual,
                    "comfort": is_comfort(points, manual), "reasons": reasons(**counts, manual=manual), **counts})
    out.sort(key=lambda f: (f["comfort"], f["manual"] == "added", f["points"]), reverse=True)
    return out


def comfort_films(user_id):
    return [f for f in films(user_id) if f["comfort"]]


def nearly(user_id, limit=6):
    """Films on their way: some signal, not there yet, not removed."""
    return [f for f in films(user_id) if not f["comfort"] and not f["manual"] and f["points"] >= 2][:limit]


def status(user_id, movie_id):
    return next((f for f in films(user_id) if f["movie_id"] == int(movie_id)), None)
