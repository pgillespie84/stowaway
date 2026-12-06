"""MP3s a basic player can read: ID3v2.3, embedded small baseline JPEG, sensible tags."""
import io
import os
import subprocess

from mutagen.id3 import ID3
from mutagen.mp3 import MP3, BitrateMode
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
    (MUSIC / "B/Beck/Odelay (1996)/cover.jpg").write_bytes(jpeg(200, (0, 0, 255)))
    scan()
    t = ID3(transcoder.ensure(track_id(p)))
    assert Image.open(io.BytesIO(t.getall("APIC")[0].data)).size == (200, 200)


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


# Basic players often skip VBR files, so everything on the card must be constant bitrate.

def test_flac_is_encoded_as_cbr_at_the_configured_bitrate(scan):
    p = make_track("F/Fun/Some Nights (2012)/01 - x.flac")
    scan()
    info = MP3(transcoder.ensure(track_id(p))).info
    assert info.bitrate_mode == BitrateMode.CBR
    assert round(info.bitrate / 1000) == config.BITRATE


def test_vbr_mp3_source_is_reencoded_as_cbr(scan):
    p = make_track("G/Gotye/Making Mirrors (2011)/01 - x.mp3")  # the fixture MP3 is VBR
    assert MP3(p).info.bitrate_mode != BitrateMode.CBR
    scan()
    info = MP3(transcoder.ensure(track_id(p))).info
    assert info.bitrate_mode == BitrateMode.CBR and round(info.bitrate / 1000) == config.BITRATE


def test_cbr_mp3_source_is_copied_without_reencoding(scan):
    p = MUSIC / "H/Hozier/Hozier (2014)/01 - x.mp3"
    p.parent.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=1",
                    "-c:a", "libmp3lame", "-b:a", "320k", str(p)], check=True)
    scan()
    assert round(MP3(transcoder.ensure(track_id(p))).info.bitrate / 1000) == 320


def test_cache_made_with_old_settings_is_redone(scan, monkeypatch):
    p = make_track("I/Imagine Dragons/Evolve (2017)/01 - x.flac")
    scan()
    tid = track_id(p)
    transcoder.ensure(tid)
    monkeypatch.setattr(config, "BITRATE", 128)
    assert round(MP3(transcoder.ensure(tid)).info.bitrate / 1000) == 128


# Small players (about 1.8" screens) choke on big embedded covers, so keep them small.

def test_default_cover_is_small_enough_for_tiny_players(scan):
    assert config.ART_SIZE <= 240
    p = make_track("J/Jewel/Pieces (1995)/01 - x.flac", cover=jpeg(1500))
    scan()
    apic = ID3(transcoder.ensure(track_id(p))).getall("APIC")[0]
    assert max(Image.open(io.BytesIO(apic.data)).size) <= 240 and len(apic.data) < 30_000


def test_changing_cover_size_redoes_cached_files(scan, monkeypatch):
    p = make_track("K/Keane/Hopes (2004)/01 - x.flac", cover=jpeg(1000))
    scan()
    tid = track_id(p)
    transcoder.ensure(tid)
    monkeypatch.setattr(config, "ART_SIZE", 100)
    apic = ID3(transcoder.ensure(tid)).getall("APIC")[0]
    assert Image.open(io.BytesIO(apic.data)).size == (100, 100)


def test_cover_size_zero_embeds_no_art(scan, monkeypatch):
    monkeypatch.setattr(config, "ART_SIZE", 0)
    p = make_track("L/Lorde/Melodrama (2017)/01 - x.flac", cover=jpeg(800))
    scan()
    assert ID3(transcoder.ensure(track_id(p))).getall("APIC") == []
