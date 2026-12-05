"""MP3s a basic player can read: ID3v2.3, embedded small baseline JPEG, sensible tags."""
import io
import os

from mutagen.id3 import ID3
from mutagen.mp3 import MP3
from PIL import Image

from conftest import MUSIC, jpeg, make_track

from stowaway import config, db, transcoder


def track_id(path):
    return db.conn().execute("SELECT id FROM tracks WHERE path=?", (str(path),)).fetchone()[0]


def test_flac_becomes_id3v23_mp3_with_tags_and_small_art(scan):
    p = make_track("A/Adele/25 (2015)/01 - Hello.flac",
                   {"title": "Hello", "artist": "Adele", "albumartist": "Adele", "album": "25", "date": "2015",
                    "tracknumber": "1", "genre": "Pop"}, cover=jpeg(1200))
    scan()
    out = transcoder.ensure(track_id(p))
    t = ID3(out)
    assert t.version[:2] == (2, 3)
    assert (str(t["TIT2"]), str(t["TPE1"]), str(t["TPE2"]), str(t["TALB"]), str(t["TDRC"]), str(t["TRCK"]), str(t["TCON"])) \
        == ("Hello", "Adele", "Adele", "25", "2015", "1", "Pop")
    art = Image.open(io.BytesIO(t.getall("APIC")[0].data))
    assert art.format == "JPEG" and max(art.size) == config.ART_SIZE
    assert "progression" not in art.info and "progressive" not in art.info
    assert MP3(out).info.length > 0.5


def test_cover_file_in_folder_is_used_when_nothing_embedded(scan):
    p = make_track("B/Beck/Odelay (1996)/01 - x.flac")
    (MUSIC / "B/Beck/Odelay (1996)/cover.jpg").write_bytes(jpeg(300, (0, 0, 255)))
    scan()
    t = ID3(transcoder.ensure(track_id(p)))
    assert Image.open(io.BytesIO(t.getall("APIC")[0].data)).size == (300, 300)


def test_mp3_source_is_copied_and_retagged_as_v23(scan):
    p = make_track("C/Cake/Fashion (1996)/01 - Frank.mp3", {"title": "Frank", "artist": "Cake", "album": "Fashion"})
    scan()
    t = ID3(transcoder.ensure(track_id(p)))
    assert t.version[:2] == (2, 3) and str(t["TIT2"]) == "Frank"


def test_cached_mp3_is_reused_until_the_source_changes(scan):
    p = make_track("D/Dido/No Angel (1999)/01 - x.flac", {"title": "Old"})
    scan()
    tid = track_id(p)
    first = transcoder.ensure(tid)
    stamp = first.stat().st_mtime_ns
    assert transcoder.ensure(tid).stat().st_mtime_ns == stamp  # reused

    from mutagen.flac import FLAC
    f = FLAC(p); f["title"] = "New"; f.save()
    os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 10))
    scan()
    assert str(ID3(transcoder.ensure(tid))["TIT2"]) == "New"


def test_failed_conversion_is_reported_not_raised(scan):
    bad = MUSIC / "Z/Zed/Bad (2000)/01 - x.flac"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"garbage")
    scan()
    tid = track_id(bad)
    assert transcoder.ensure(tid) is None
    assert tid in transcoder.state["failed"]


def test_eviction_removes_unselected_tracks_first(scan, monkeypatch):
    ps = [make_track(f"E/Eve/One (2000)/0{i} - t{i}.flac", {"title": f"t{i}", "tracknumber": i}) for i in (1, 2, 3)]
    scan()
    ids = [track_id(p) for p in ps]
    for i in ids:
        transcoder.ensure(i)
    c = db.conn()
    c.execute("INSERT INTO kids(id, name) VALUES (1, 'Ana')")
    c.execute("INSERT INTO sel_tracks VALUES (1, ?)", (ids[0],))
    c.commit()
    one = c.execute("SELECT size FROM cache WHERE track_id=?", (ids[0],)).fetchone()[0]
    monkeypatch.setattr(config, "CACHE_CAP_GB", (one * 1.5) / 1024**3)
    transcoder.evict()
    left = [r[0] for r in c.execute("SELECT track_id FROM cache")]
    assert left == [ids[0]]
    assert transcoder.mp3_path(ids[0]).exists() and not transcoder.mp3_path(ids[1]).exists()
