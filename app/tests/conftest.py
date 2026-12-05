"""Test setup: a throwaway music library and data dir, plus helpers that make real (1 second) audio files."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(tempfile.mkdtemp(prefix="stowaway-test-"))
MUSIC = ROOT / "music"
DATA = ROOT / "data"
MUSIC.mkdir()
# config is read at import time, so this must happen before stowaway is imported
os.environ.update(STOWAWAY_MUSIC=str(MUSIC), STOWAWAY_DATA=str(DATA), STOWAWAY_WORKERS="1", STOWAWAY_BACKGROUND="0",
                  STOWAWAY_STATIC=str(ROOT / "no-static"))

from mutagen.flac import FLAC, Picture  # noqa: E402
from mutagen.id3 import ID3, TIT2, TPE1, TALB, TRCK  # noqa: E402
from PIL import Image  # noqa: E402

from stowaway import db, transcoder  # noqa: E402

_BASE: dict[str, Path] = {}


def _base(ext: str) -> Path:
    """One silent-ish 1s file per format, generated once and copied."""
    if ext not in _BASE:
        out = ROOT / f"base{ext}"
        codec = {".flac": ["-c:a", "flac"], ".mp3": ["-c:a", "libmp3lame", "-q:a", "9"],
                 ".m4a": ["-c:a", "aac"], ".wav": []}[ext]
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=1",
                        *codec, str(out)], check=True)
        _BASE[ext] = out
    return _BASE[ext]


def jpeg(size=800, color=(200, 80, 60)) -> bytes:
    import io
    b = io.BytesIO()
    Image.new("RGB", (size, size), color).save(b, "JPEG")
    return b.getvalue()


def make_track(rel: str, tags: dict | None = None, cover: bytes | None = None) -> Path:
    """Creates MUSIC/rel as a real audio file with the given tags (FLAC/MP3)."""
    p = MUSIC / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_base(p.suffix.lower()), p)
    if p.suffix.lower() == ".flac":
        f = FLAC(p)
        for k, v in (tags or {}).items():
            f[k] = str(v)
        if cover:
            pic = Picture()
            pic.type, pic.mime, pic.data = 3, "image/jpeg", cover
            f.add_picture(pic)
        f.save()
    elif p.suffix.lower() == ".mp3" and tags:
        t = ID3()
        m = {"title": TIT2, "artist": TPE1, "album": TALB, "tracknumber": TRCK}
        for k, v in tags.items():
            if k in m:
                t.add(m[k](encoding=3, text=str(v)))
        t.save(p, v2_version=4)  # deliberately v2.4: Stowaway must rewrite as v2.3
    return p


@pytest.fixture(autouse=True)
def clean():
    """Every test starts with an empty library, database and cache."""
    db.init()
    c = db.conn()
    for t in ["sel_tracks", "sel_albums", "hidden", "cache", "tracks", "albums", "kids"]:
        c.execute(f"DELETE FROM {t}")
    c.commit()
    shutil.rmtree(MUSIC, ignore_errors=True)
    MUSIC.mkdir()
    shutil.rmtree(transcoder.MP3_DIR.parent, ignore_errors=True)
    transcoder.state["failed"].clear()
    yield


@pytest.fixture
def scan():
    from stowaway import scanner

    def run():
        scanner.scan()
        assert scanner.state["error"] is None
    return run


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from stowaway.main import app
    with TestClient(app) as c:
        yield c


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(ROOT, ignore_errors=True)
