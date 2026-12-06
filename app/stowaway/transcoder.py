"""Converts tracks to MP3 in a persistent cache and prepares album art for small players."""
import io
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from mutagen import File as MFile
from mutagen.flac import FLAC
from mutagen.id3 import APIC, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, ID3NoHeaderError
from mutagen.mp3 import MP3, BitrateMode
from mutagen.mp4 import MP4
from PIL import Image

from . import config, db

log = logging.getLogger("stowaway.transcode")

MP3_DIR = config.CACHE_DIR / "mp3"
ART_DIR = config.CACHE_DIR / "art"
TMP_DIR = config.CACHE_DIR / "tmp"

_q: "queue.Queue[int]" = queue.Queue()
_queued: set[int] = set()
_qlock = threading.Lock()
_track_locks: dict[int, threading.Lock] = {}
_art_lock = threading.Lock()
state = {"active": 0, "failed": {}}


def mp3_path(track_id: int) -> Path:
    return MP3_DIR / f"{track_id}.mp3"


def _lock_for(track_id: int) -> threading.Lock:
    with _qlock:
        return _track_locks.setdefault(track_id, threading.Lock())


# ---------- artwork ----------

def _embedded_art(path: str) -> bytes | None:
    try:
        f = MFile(path)
        if isinstance(f, FLAC):
            pics = sorted(f.pictures, key=lambda p: p.type != 3)  # 3 = front cover
            return pics[0].data if pics else None
        if isinstance(f, MP4):
            covr = (f.tags or {}).get("covr")
            return bytes(covr[0]) if covr else None
        if f is not None and f.tags is not None:
            apics = [t for t in f.tags.values() if isinstance(t, APIC)]
            apics.sort(key=lambda p: p.type != 3)
            return apics[0].data if apics else None
    except Exception:
        return None
    return None


def album_art(album_id: int, size: int | None = None) -> Path | None:
    """Returns a <=ART_SIZE baseline JPEG for the album, generated once per size and cached.
    ART_SIZE 0 means no cover art at all."""
    size = config.ART_SIZE if size is None else size
    if size <= 0:
        return None
    out = ART_DIR / f"{album_id}_{size}.jpg"
    if out.exists():
        return out
    c = db.conn()
    a = c.execute("SELECT art_path FROM albums WHERE id=?", (album_id,)).fetchone()
    if not a:
        return None
    data = None
    if a["art_path"] and os.path.exists(a["art_path"]):
        data = Path(a["art_path"]).read_bytes()
    else:
        for t in c.execute("SELECT path FROM tracks WHERE album_id=? ORDER BY discnum, tracknum LIMIT 3", (album_id,)):
            data = _embedded_art(t["path"])
            if data:
                break
    if not data:
        return None
    try:
        img = Image.open(io.BytesIO(data))
        img = img.convert("RGB")
        img.thumbnail((size, size), Image.LANCZOS)
        with _art_lock:
            ART_DIR.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp")
            img.save(tmp, "JPEG", quality=88, progressive=False, optimize=True)
            os.replace(tmp, out)
        return out
    except Exception as e:
        log.warning("art failed for album %s: %s", album_id, e)
        return None


# ---------- conversion ----------

def _tag(dest: Path, t, art: Path | None):
    try:  # start clean: copied MP3s can carry odd tags, players choke on ID3v2.4
        ID3(dest).delete(dest)
    except ID3NoHeaderError:
        pass
    tags = ID3()
    tags.add(TIT2(encoding=1, text=t["title"]))
    tags.add(TPE1(encoding=1, text=t["artist"] or t["albumartist"]))
    tags.add(TPE2(encoding=1, text=t["albumartist"]))
    tags.add(TALB(encoding=1, text=t["album"]))
    if t["year"]:
        tags.add(TDRC(encoding=1, text=t["year"]))
    if t["tracknum"]:
        tags.add(TRCK(encoding=1, text=str(t["tracknum"])))
    if t["discnum"]:
        tags.add(TPOS(encoding=1, text=f"{t['discnum']}/{t['disctotal']}" if t["disctotal"] else str(t["discnum"])))
    genre = None
    try:
        src = MFile(t["path"], easy=True)
        g = src.tags.get("genre") if src and src.tags else None
        genre = g[0] if g else None
    except Exception:
        pass
    if genre:
        tags.add(TCON(encoding=1, text=genre))
    if art:
        tags.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="", data=art.read_bytes()))
    tags.save(dest, v2_version=3, v1=0)


def _is_cbr_mp3(path: str) -> bool:
    """A constant-bitrate MP3 source can be copied as-is; anything else is encoded."""
    if not path.lower().endswith(".mp3"):
        return False
    try:
        return MP3(path).info.bitrate_mode == BitrateMode.CBR
    except Exception:
        return False


def ensure(track_id: int) -> Path | None:
    """Makes sure the MP3 for a track is in the cache and returns its path."""
    with _lock_for(track_id):
        c = db.conn()
        t = c.execute(
            """SELECT t.*, a.albumartist, a.album, a.year, a.id AS aid FROM tracks t
               JOIN albums a ON a.id=t.album_id WHERE t.id=?""",
            (track_id,),
        ).fetchone()
        if not t:
            return None
        out = mp3_path(track_id)
        enc = f"cbr{config.BITRATE}-art{config.ART_SIZE}"
        row = c.execute("SELECT src_mtime, enc FROM cache WHERE track_id=?", (track_id,)).fetchone()
        if row and row["src_mtime"] == t["mtime"] and row["enc"] == enc and out.exists():
            c.execute("UPDATE cache SET last_used=? WHERE track_id=?", (time.time(), track_id))
            c.commit()
            return out

        state["active"] += 1
        try:
            MP3_DIR.mkdir(parents=True, exist_ok=True)
            TMP_DIR.mkdir(parents=True, exist_ok=True)
            tmp = TMP_DIR / f"{track_id}.{threading.get_ident()}.mp3"
            if _is_cbr_mp3(t["path"]):
                shutil.copyfile(t["path"], tmp)
            else:
                cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", t["path"], "-map", "0:a:0",
                       "-map_metadata", "-1", "-codec:a", "libmp3lame", "-b:a", f"{config.BITRATE}k", str(tmp)]
                r = subprocess.run(cmd, capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr.strip()[-500:])
            _tag(tmp, t, album_art(t["aid"]))
            os.replace(tmp, out)
            c.execute(
                "INSERT OR REPLACE INTO cache(track_id, src_mtime, size, last_used, enc) VALUES (?,?,?,?,?)",
                (track_id, t["mtime"], out.stat().st_size, time.time(), enc),
            )
            c.commit()
            state["failed"].pop(track_id, None)
            return out
        except Exception as e:
            log.warning("convert failed %s: %s", t["path"], e)
            state["failed"][track_id] = str(e)
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            return None
        finally:
            state["active"] -= 1


def enqueue(track_ids):
    with _qlock:
        for tid in track_ids:
            if tid not in _queued:
                _queued.add(tid)
                _q.put(tid)


def queued() -> int:
    return len(_queued)


def _worker():
    while True:
        tid = _q.get()
        try:
            ensure(tid)
        finally:
            with _qlock:
                _queued.discard(tid)
            _q.task_done()


def evict():
    """Keeps the cache under the cap, removing least-recently-used tracks nobody has selected first."""
    cap = config.CACHE_CAP_GB * 1024**3
    c = db.conn()
    total = c.execute("SELECT COALESCE(SUM(size),0) FROM cache").fetchone()[0]
    if total <= cap:
        return
    rows = c.execute(
        """SELECT cache.track_id, cache.size,
                  EXISTS(SELECT 1 FROM sel_tracks s WHERE s.track_id=cache.track_id)
                  OR EXISTS(SELECT 1 FROM sel_albums s JOIN tracks t ON t.album_id=s.album_id
                            WHERE t.id=cache.track_id) AS wanted
           FROM cache ORDER BY wanted, last_used"""
    ).fetchall()
    for r in rows:
        if total <= cap * 0.9:
            break
        mp3_path(r["track_id"]).unlink(missing_ok=True)
        c.execute("DELETE FROM cache WHERE track_id=?", (r["track_id"],))
        total -= r["size"]
    c.commit()


def clear() -> dict:
    """Empties the cache (MP3s and resized art). Returns how many tracks and bytes were removed."""
    c = db.conn()
    removed, freed = c.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM cache").fetchone()
    c.execute("DELETE FROM cache")
    c.commit()
    for d in (MP3_DIR, ART_DIR):
        shutil.rmtree(d, ignore_errors=True)
    state["failed"].clear()
    return {"removed": removed, "freed_bytes": freed}


def start():
    shutil.rmtree(TMP_DIR, ignore_errors=True)
    for _ in range(config.WORKERS):
        threading.Thread(target=_worker, daemon=True, name="transcode").start()
