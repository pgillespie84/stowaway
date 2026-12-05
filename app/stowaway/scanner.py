"""Walks the music share and builds the album/track catalog from tags, using folder names as a fallback."""
import logging
import os
import re
import threading
from pathlib import Path

import mutagen

from . import config, db

log = logging.getLogger("stowaway.scan")

state = {"running": False, "scanned": 0, "total": 0, "error": None}
_lock = threading.Lock()

YEAR_IN_FOLDER = re.compile(r"^(.*?)\s*[\(\[](\d{4})[\)\]]\s*$")
TRACK_IN_NAME = re.compile(r"^(?:(\d)[-.])?(\d{1,3})\s*[-._ ]\s*(.+)$")
DISC_FOLDER = re.compile(r"^(cd|disc|disk)\s*\d+$", re.I)


def _first(tags, key):
    v = tags.get(key) if tags else None
    if isinstance(v, list):
        v = v[0] if v else None
    return str(v).strip() if v else None


def _num(s):
    if not s:
        return None, None
    parts = str(s).split("/")
    try:
        n = int(parts[0])
    except ValueError:
        return None, None
    tot = None
    if len(parts) > 1:
        try:
            tot = int(parts[1])
        except ValueError:
            pass
    return n, tot


def find_art(folder: Path) -> str | None:
    """Looks for a cover image in the album folder, then its parent (for CD1/CD2 layouts)."""
    for d in (folder, folder.parent) if DISC_FOLDER.match(folder.name) else (folder,):
        try:
            files = {f.name.lower(): f for f in d.iterdir() if f.is_file()}
        except OSError:
            continue
        for name in config.ART_NAMES:
            for ext in config.ART_EXTS:
                if name + ext in files:
                    return str(files[name + ext])
        imgs = [f for n, f in files.items() if Path(n).suffix in config.ART_EXTS]
        if imgs:
            return str(max(imgs, key=lambda f: f.stat().st_size))
    return None


def read_track(path: Path) -> dict:
    try:
        mf = mutagen.File(path, easy=True)
    except Exception:
        mf = None
    tags = mf.tags if mf is not None and mf.tags is not None else {}
    duration = mf.info.length if mf is not None and mf.info else None

    folder = path.parent
    album_folder = folder.parent if DISC_FOLDER.match(folder.name) else folder
    m = YEAR_IN_FOLDER.match(album_folder.name)
    f_album, f_year = (m.group(1), m.group(2)) if m else (album_folder.name, None)
    f_artist = album_folder.parent.name
    tm = TRACK_IN_NAME.match(path.stem)
    f_track = int(tm.group(2)) if tm else None
    f_title = tm.group(3) if tm else path.stem

    artist = _first(tags, "artist") or f_artist
    tracknum, _ = _num(_first(tags, "tracknumber"))
    discnum, disctotal = _num(_first(tags, "discnumber"))
    date = _first(tags, "date") or _first(tags, "originaldate")
    return {
        "artist": artist,
        # no album-artist tag: trust the Artist folder, not the track artist (which splits albums on "feat." guests)
        "albumartist": _first(tags, "albumartist") or _first(tags, "album artist") or f_artist,
        "album": _first(tags, "album") or f_album,
        "year": (date[:4] if date and date[:4].isdigit() else None) or f_year,
        "title": _first(tags, "title") or f_title,
        "tracknum": tracknum or f_track,
        "discnum": discnum,
        "disctotal": disctotal,
        "duration": duration,
    }


def _album_id(c, info, art_cache, folder):
    # year is part of the key: an artist can release two albums with the same title (e.g. self-titled)
    key = f"{info['albumartist'].lower()}|{info['album'].lower()}|{info['year'] or ''}"
    row = c.execute("SELECT id, art_path FROM albums WHERE key=?", (key,)).fetchone()
    if folder not in art_cache:
        art_cache[folder] = find_art(Path(folder))
    art = art_cache[folder]
    if row:
        c.execute(
            "UPDATE albums SET seen=1, art_path=COALESCE(?, art_path) WHERE id=?",
            (art, row["id"]),
        )
        return row["id"]
    cur = c.execute(
        "INSERT INTO albums(key, albumartist, album, year, art_path) VALUES (?,?,?,?,?)",
        (key, info["albumartist"], info["album"], info["year"], art),
    )
    return cur.lastrowid


def scan():
    if not _lock.acquire(blocking=False):
        return
    try:
        state.update(running=True, scanned=0, total=0, error=None)
        files = []
        for root, _dirs, names in os.walk(config.MUSIC_ROOT):
            for n in names:
                if Path(n).suffix.lower() in config.AUDIO_EXTS and not n.startswith("._"):
                    files.append(Path(root) / n)
        state["total"] = len(files)
        c = db.conn()
        c.execute("UPDATE tracks SET seen=0")
        c.execute("UPDATE albums SET seen=0")
        known = {r["path"]: r for r in c.execute("SELECT id, path, mtime, size, album_id FROM tracks")}
        art_cache: dict[str, str | None] = {}
        for i, p in enumerate(files, 1):
            try:
                st = p.stat()
                k = known.get(str(p))
                if k and k["mtime"] == st.st_mtime and k["size"] == st.st_size:
                    c.execute("UPDATE tracks SET seen=1 WHERE id=?", (k["id"],))
                    c.execute("UPDATE albums SET seen=1 WHERE id=?", (k["album_id"],))
                else:
                    info = read_track(p)
                    album_id = _album_id(c, info, art_cache, str(p.parent))
                    c.execute(
                        """INSERT INTO tracks(path, album_id, artist, title, tracknum, discnum, disctotal,
                                              duration, mtime, size, seen)
                           VALUES (?,?,?,?,?,?,?,?,?,?,1)
                           ON CONFLICT(path) DO UPDATE SET album_id=excluded.album_id, artist=excluded.artist,
                             title=excluded.title, tracknum=excluded.tracknum, discnum=excluded.discnum,
                             disctotal=excluded.disctotal, duration=excluded.duration, mtime=excluded.mtime,
                             size=excluded.size, seen=1""",
                        (str(p), album_id, info["artist"], info["title"], info["tracknum"], info["discnum"],
                         info["disctotal"], info["duration"], st.st_mtime, st.st_size),
                    )
            except Exception as e:  # one bad file must not stop the scan
                log.warning("skipping %s: %s", p, e)
            state["scanned"] = i
            if i % 500 == 0:
                c.commit()
        c.execute("DELETE FROM tracks WHERE seen=0")
        c.execute("DELETE FROM albums WHERE seen=0 OR id NOT IN (SELECT DISTINCT album_id FROM tracks)")
        c.commit()
        log.info("scan done: %d files", len(files))
    except Exception as e:
        log.exception("scan failed")
        state["error"] = str(e)
    finally:
        state["running"] = False
        _lock.release()


def scan_async():
    threading.Thread(target=scan, daemon=True, name="scan").start()
