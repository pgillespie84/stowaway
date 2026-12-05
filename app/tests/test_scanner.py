"""The catalog: tags first, folder names fill the gaps."""
from conftest import MUSIC, jpeg, make_track

from stowaway import db
from stowaway.scanner import find_art, read_track


def albums():
    return [dict(r) for r in db.conn().execute("SELECT * FROM albums ORDER BY albumartist, album, year")]


def test_tags_are_used_when_present():
    p = make_track("A/Adele/25 (2015)/01 - x.flac",
                   {"title": "Hello", "artist": "Adele", "albumartist": "Adele", "album": "25",
                    "date": "2015-11-20", "tracknumber": "1/11", "discnumber": "1/1"})
    t = read_track(p)
    assert (t["title"], t["album"], t["year"], t["tracknum"], t["discnum"]) == ("Hello", "25", "2015", 1, 1)


def test_untagged_file_falls_back_to_folder_layout():
    p = make_track("B/Bastille/Bad Blood (2013)/04 - Pompeii.flac")
    t = read_track(p)
    assert (t["albumartist"], t["album"], t["year"], t["tracknum"], t["title"]) == \
        ("Bastille", "Bad Blood", "2013", 4, "Pompeii")


def test_missing_album_artist_uses_folder_not_featured_track_artist(scan):
    # regression: "Eminem, Pink – Revival" became its own album
    make_track("E/Eminem/Revival (2017)/01 - Walk.flac", {"artist": "Eminem", "album": "Revival", "title": "Walk"})
    make_track("E/Eminem/Revival (2017)/02 - Need.flac", {"artist": "Eminem, Pink", "album": "Revival", "title": "Need"})
    scan()
    assert [(a["albumartist"], a["album"]) for a in albums()] == [("Eminem", "Revival")]


def test_disc_subfolders_belong_to_the_parent_album(scan):
    make_track("D/Dave/Crash (1996)/CD1/01 - So Much.flac")
    make_track("D/Dave/Crash (1996)/CD2/01 - Two Step.flac")
    scan()
    assert [(a["albumartist"], a["album"], a["year"]) for a in albums()] == [("Dave", "Crash", "1996")]


def test_same_title_different_year_are_different_albums(scan):
    make_track("W/Weezer/Weezer (1994)/01 - Buddy.flac", {"albumartist": "Weezer", "album": "Weezer", "date": "1994", "title": "Buddy"})
    make_track("W/Weezer/Weezer (2001)/01 - Hash.flac", {"albumartist": "Weezer", "album": "Weezer", "date": "2001", "title": "Hash"})
    scan()
    assert [(a["album"], a["year"]) for a in albums()] == [("Weezer", "1994"), ("Weezer", "2001")]


def test_cover_file_is_preferred_and_disc_folders_look_in_parent():
    make_track("X/Art/Al (2000)/CD1/01 - a.flac")
    (MUSIC / "X/Art/Al (2000)/back.jpg").write_bytes(jpeg(900))
    (MUSIC / "X/Art/Al (2000)/cover.jpg").write_bytes(jpeg(100))
    assert find_art(MUSIC / "X/Art/Al (2000)/CD1").endswith("cover.jpg")


def test_rescan_drops_deleted_files_and_empty_albums(scan):
    keep = make_track("K/Keep/One (2001)/01 - a.flac")
    gone = make_track("G/Gone/Two (2002)/01 - b.flac")
    scan()
    gone.unlink()
    scan()
    assert [a["albumartist"] for a in albums()] == ["Keep"]
    assert db.conn().execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 1
    assert keep.exists()


def test_a_corrupt_file_does_not_stop_the_scan(scan):
    make_track("G/Good/Fine (2000)/01 - ok.flac")
    bad = MUSIC / "B/Bad/Broken (2000)/01 - bad.flac"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"not really flac")
    scan()
    assert "Good" in [a["albumartist"] for a in albums()]


def test_mac_resource_forks_are_ignored(scan):
    make_track("A/Art/Al (2000)/01 - a.flac")
    (MUSIC / "A/Art/Al (2000)/._01 - a.flac").write_bytes(b"junk")
    scan()
    assert db.conn().execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 1
