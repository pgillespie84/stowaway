import logging
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, scanner, transcoder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(_app):
    db.init()
    if config.BACKGROUND:
        transcoder.start()
        threading.Thread(target=_nightly, daemon=True).start()
        if db.conn().execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 0:
            scanner.scan_async()
        else:  # pick up conversions that were pending when the container stopped
            transcoder.enqueue([r[0] for r in db.conn().execute(_SELECTED_ALL)])
    yield


app = FastAPI(title="Stowaway", lifespan=lifespan)


# ---------- card file names ----------

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


_ASCII = str.maketrans({"’": "'", "‘": "'", "“": "'", "”": "'", "–": "-", "—": "-", "…": "..."})


def safe(name: str, limit: int = 60) -> str:
    # cheap player fonts often lack typographic punctuation, so flatten it
    s = _BAD.sub("_", (name or "Unknown").translate(_ASCII)).strip()
    s = re.sub(r"\s+", " ", s)[:limit].rstrip(" .")
    return s or "Unknown"


def album_dir(a) -> str:
    album = f"{a['album']} ({a['year']})" if a["year"] else a["album"]
    return f"{safe(a['albumartist'])}/{safe(album)}"


def track_name(t, multi_disc: bool) -> str:
    n = f"{t['tracknum']:02d}" if t["tracknum"] else "00"
    if multi_disc and t["discnum"]:
        n = f"{t['discnum']}-{n}"
    return f"{n} - {safe(t['title'], 80)}.mp3"


# ---------- startup ----------

def _nightly():
    last = None
    while True:
        now = datetime.now()
        if now.hour == config.RESCAN_HOUR and last != now.date():
            last = now.date()
            scanner.scan()
            transcoder.evict()
        time.sleep(300)


_SELECTED_ALL = """SELECT t.id FROM tracks t JOIN sel_albums s ON s.album_id=t.album_id
                   UNION SELECT track_id FROM sel_tracks"""


# ---------- kids ----------

class KidIn(BaseModel):
    name: str
    color: str = "#4f7cff"
    card_gb: float = 16


@app.get("/api/kids")
def kids():
    return [dict(r) for r in db.conn().execute("SELECT * FROM kids ORDER BY name")]


@app.post("/api/kids")
def add_kid(k: KidIn):
    with db.tx() as c:
        cur = c.execute("INSERT INTO kids(name, color, card_gb) VALUES (?,?,?)", (k.name, k.color, k.card_gb))
    return {"id": cur.lastrowid}


@app.put("/api/kids/{kid_id}")
def edit_kid(kid_id: int, k: KidIn):
    with db.tx() as c:
        c.execute("UPDATE kids SET name=?, color=?, card_gb=? WHERE id=?", (k.name, k.color, k.card_gb, kid_id))
    return {"ok": True}


@app.delete("/api/kids/{kid_id}")
def del_kid(kid_id: int):
    with db.tx() as c:
        c.execute("DELETE FROM kids WHERE id=?", (kid_id,))
    return {"ok": True}


# ---------- library ----------

@app.get("/api/albums")
def albums(kid: int | None = None, q: str = ""):
    sql = """SELECT a.id, a.albumartist, a.album, a.year, COUNT(t.id) AS tracks,
                    COALESCE(SUM(t.duration),0) AS duration
             FROM albums a JOIN tracks t ON t.album_id=a.id"""
    args: list = []
    where = []
    if kid is not None:
        where.append("a.id NOT IN (SELECT album_id FROM hidden WHERE kid_id=?)")
        args.append(kid)
    if q:
        where.append("(a.album LIKE ? OR a.albumartist LIKE ? OR t.title LIKE ?)")
        args += [f"%{q}%"] * 3
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " GROUP BY a.id ORDER BY a.albumartist COLLATE NOCASE, a.year, a.album COLLATE NOCASE"
    return [dict(r) for r in db.conn().execute(sql, args)]


@app.get("/api/albums/{album_id}")
def album(album_id: int):
    c = db.conn()
    a = c.execute("SELECT * FROM albums WHERE id=?", (album_id,)).fetchone()
    if not a:
        raise HTTPException(404)
    tracks = c.execute(
        """SELECT t.id, t.title, t.artist, t.tracknum, t.discnum, t.duration,
                  (SELECT 1 FROM cache WHERE track_id=t.id) AS ready
           FROM tracks t WHERE album_id=? ORDER BY discnum, tracknum, title""",
        (album_id,),
    ).fetchall()
    return {**dict(a), "art_path": None, "tracks": [dict(t) for t in tracks]}


@app.get("/api/art/{album_id}")
def art(album_id: int):
    p = transcoder.album_art(album_id, config.ART_SIZE or 240)  # app thumbnails even when the card gets none
    if not p:
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


# ---------- selection ----------

class SelChange(BaseModel):
    add_albums: list[int] = []
    remove_albums: list[int] = []
    add_tracks: list[int] = []
    remove_tracks: list[int] = []


@app.get("/api/kids/{kid_id}/selection")
def selection(kid_id: int):
    c = db.conn()
    return {
        "albums": [r[0] for r in c.execute("SELECT album_id FROM sel_albums WHERE kid_id=?", (kid_id,))],
        "tracks": [r[0] for r in c.execute("SELECT track_id FROM sel_tracks WHERE kid_id=?", (kid_id,))],
    }


@app.post("/api/kids/{kid_id}/selection")
def change_selection(kid_id: int, ch: SelChange):
    with db.tx() as c:
        c.executemany("INSERT OR IGNORE INTO sel_albums VALUES (?,?)", [(kid_id, a) for a in ch.add_albums])
        c.executemany("DELETE FROM sel_albums WHERE kid_id=? AND album_id=?", [(kid_id, a) for a in ch.remove_albums])
        # picking a whole album makes its individual track picks redundant
        for a in ch.add_albums:
            c.execute("DELETE FROM sel_tracks WHERE kid_id=? AND track_id IN (SELECT id FROM tracks WHERE album_id=?)",
                      (kid_id, a))
        c.executemany("INSERT OR IGNORE INTO sel_tracks VALUES (?,?)", [(kid_id, t) for t in ch.add_tracks])
        c.executemany("DELETE FROM sel_tracks WHERE kid_id=? AND track_id=?", [(kid_id, t) for t in ch.remove_tracks])
    new = list(ch.add_tracks)
    for a in ch.add_albums:
        new += [r[0] for r in db.conn().execute("SELECT id FROM tracks WHERE album_id=? ORDER BY discnum, tracknum", (a,))]
    transcoder.enqueue(new)
    return selection(kid_id)


def _manifest_rows(kid_id: int):
    return db.conn().execute(
        """SELECT t.id, t.title, t.tracknum, t.discnum, t.duration, a.id AS album_id, a.albumartist, a.album, a.year,
                  (SELECT MAX(discnum) FROM tracks x WHERE x.album_id=a.id) AS maxdisc,
                  cache.size AS cached_size
           FROM tracks t JOIN albums a ON a.id=t.album_id LEFT JOIN cache ON cache.track_id=t.id
           WHERE (t.album_id IN (SELECT album_id FROM sel_albums WHERE kid_id=:k)
                  OR t.id IN (SELECT track_id FROM sel_tracks WHERE kid_id=:k))
             AND t.album_id NOT IN (SELECT album_id FROM hidden WHERE kid_id=:k)
           ORDER BY a.albumartist, a.album, t.discnum, t.tracknum""",
        {"k": kid_id},
    ).fetchall()


@app.get("/api/kids/{kid_id}/manifest")
def manifest(kid_id: int):
    """Every file that should be on this kid's card, with its path, size and whether it is ready."""
    files, albums_seen, used = [], set(), set()
    for r in _manifest_rows(kid_id):
        d = album_dir(r)
        name = track_name(r, (r["maxdisc"] or 1) > 1)
        dest = f"{d}/{name}"
        i = 2
        while dest.lower() in used:  # duplicate titles/numbers
            dest = f"{d}/{name[:-4]} ({i}).mp3"
            i += 1
        used.add(dest.lower())
        est = int((r["duration"] or 240) * config.BITRATE * 1000 / 8)
        files.append({
            "dest": dest, "url": f"/api/tracks/{r['id']}.mp3", "track_id": r["id"],
            "size": r["cached_size"] or est, "ready": r["cached_size"] is not None,
            "album_id": r["album_id"], "label": f"{r['albumartist']} – {r['title']}",
        })
        if config.ART_SIZE > 0 and r["album_id"] not in albums_seen:
            albums_seen.add(r["album_id"])
            files.append({"dest": f"{d}/folder.jpg", "url": f"/api/art/{r['album_id']}", "art": True,
                          "size": 60_000, "ready": True, "album_id": r["album_id"]})
    return {"files": files}


@app.get("/api/tracks/{track_id}.mp3")
def track_mp3(track_id: int):
    p = transcoder.ensure(track_id)
    if not p:
        raise HTTPException(500, transcoder.state["failed"].get(track_id, "conversion failed"))
    return FileResponse(p, media_type="audio/mpeg")


# ---------- admin ----------

class HiddenChange(BaseModel):
    album_ids: list[int]
    hidden: bool


@app.get("/api/kids/{kid_id}/hidden")
def hidden(kid_id: int):
    return [r[0] for r in db.conn().execute("SELECT album_id FROM hidden WHERE kid_id=?", (kid_id,))]


@app.post("/api/kids/{kid_id}/hidden")
def set_hidden(kid_id: int, h: HiddenChange):
    with db.tx() as c:
        if h.hidden:
            c.executemany("INSERT OR IGNORE INTO hidden VALUES (?,?)", [(kid_id, a) for a in h.album_ids])
        else:
            c.executemany("DELETE FROM hidden WHERE kid_id=? AND album_id=?", [(kid_id, a) for a in h.album_ids])
    return hidden(kid_id)


@app.post("/api/admin/rescan")
def rescan():
    scanner.scan_async()
    return {"ok": True}


@app.post("/api/admin/clear-cache")
def clear_cache():
    r = transcoder.clear()
    transcoder.enqueue([row[0] for row in db.conn().execute(_SELECTED_ALL)])  # cards stay ready
    return r


@app.get("/api/status")
def status():
    c = db.conn()
    return {
        "scan": scanner.state,
        "queued": transcoder.queued(),
        "converting": transcoder.state["active"],
        "failed": len(transcoder.state["failed"]),
        "albums": c.execute("SELECT COUNT(*) FROM albums").fetchone()[0],
        "tracks": c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0],
        "cache_gb": round(c.execute("SELECT COALESCE(SUM(size),0) FROM cache").fetchone()[0] / 1024**3, 2),
        "cache_cap_gb": config.CACHE_CAP_GB,
    }


# ---------- frontend ----------

if config.STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=config.STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = (config.STATIC_DIR / path).resolve()
        if path and f.is_file() and f.is_relative_to(config.STATIC_DIR.resolve()):
            return FileResponse(f)  # favicon, icons
        return FileResponse(config.STATIC_DIR / "index.html")
