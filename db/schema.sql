-- Cinematch database schema.
-- Safe to run more than once: it creates missing tables and upgrades older
-- databases where watched_movies had no user_id.

CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    username      TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS watched_movies (
    id           SERIAL PRIMARY KEY,
    user_id      INTEGER REFERENCES users(id) ON DELETE CASCADE,
    movie_id     INTEGER NOT NULL,
    movie_title  TEXT,
    watch_count  INTEGER NOT NULL DEFAULT 1,
    last_watched TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Upgrade path for databases created before watch history was per user.
-- Old rows keep user_id NULL because there is no way to know whose they were.
ALTER TABLE watched_movies ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;
CREATE UNIQUE INDEX IF NOT EXISTS watched_movies_user_movie_key
    ON watched_movies (user_id, movie_id);

CREATE TABLE IF NOT EXISTS mood_logs (
    id        SERIAL PRIMARY KEY,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mood      TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS mood_logs_user_time_idx ON mood_logs (user_id, timestamp);

-- Comfort film signals (see app/comfort.py). The app also creates this table
-- on first use, so older databases pick it up without a reset.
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
