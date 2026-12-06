import sqlite3
import threading
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE NOT NULL,          -- folder path relative to music root + album tag
    albumartist TEXT NOT NULL,
    album TEXT NOT NULL,
    year TEXT,
    art_path TEXT,                     -- absolute path to cover file, if any
    seen INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,         -- absolute source path
    album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    artist TEXT, title TEXT NOT NULL,
    tracknum INTEGER, discnum INTEGER, disctotal INTEGER,
    duration REAL, mtime REAL NOT NULL, size INTEGER NOT NULL,
    seen INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS tracks_album ON tracks(album_id);
CREATE TABLE IF NOT EXISTS cache (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    src_mtime REAL NOT NULL,
    size INTEGER NOT NULL,
    last_used REAL NOT NULL,
    enc TEXT
);
CREATE TABLE IF NOT EXISTS kids (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#4f7cff',
    card_gb REAL NOT NULL DEFAULT 16
);
CREATE TABLE IF NOT EXISTS sel_albums (
    kid_id INTEGER REFERENCES kids(id) ON DELETE CASCADE,
    album_id INTEGER REFERENCES albums(id) ON DELETE CASCADE,
    PRIMARY KEY (kid_id, album_id)
);
CREATE TABLE IF NOT EXISTS sel_tracks (
    kid_id INTEGER REFERENCES kids(id) ON DELETE CASCADE,
    track_id INTEGER REFERENCES tracks(id) ON DELETE CASCADE,
    PRIMARY KEY (kid_id, track_id)
);
CREATE TABLE IF NOT EXISTS hidden (
    kid_id INTEGER REFERENCES kids(id) ON DELETE CASCADE,
    album_id INTEGER REFERENCES albums(id) ON DELETE CASCADE,
    PRIMARY KEY (kid_id, album_id)
);
"""

_local = threading.local()


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        _local.conn = c
    return c


@contextmanager
def tx():
    c = conn()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise


def init():
    conn().executescript(SCHEMA)
    cols = [r[1] for r in conn().execute("PRAGMA table_info(cache)")]
    if "enc" not in cols:  # caches from before CBR: re-encode on next use
        conn().execute("ALTER TABLE cache ADD COLUMN enc TEXT")
    conn().commit()
