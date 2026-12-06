"""Profiles, selection, hiding and the card manifest, through the HTTP API."""
from conftest import make_track


def library(scan):
    for n in (1, 2, 3):
        make_track(f"A/Abba/Gold (1992)/0{n} - Song {n}.flac",
                   {"albumartist": "Abba", "album": "Gold", "date": "1992", "title": f"Song {n}", "tracknumber": n})
    make_track("B/Beck/Odelay (1996)/01 - Devils Haircut.flac",
               {"albumartist": "Beck", "album": "Odelay", "date": "1996", "title": "Devils Haircut", "tracknumber": 1})
    scan()


def kid(client, name="Ana"):
    return client.post("/api/kids", json={"name": name, "card_gb": 8}).json()["id"]


def album_id(client, name):
    return next(a["id"] for a in client.get("/api/albums").json() if a["album"] == name)


def dests(client, k):
    return [f["dest"] for f in client.get(f"/api/kids/{k}/manifest").json()["files"]]


def test_kids_can_be_added_renamed_and_removed(client):
    k = kid(client)
    client.put(f"/api/kids/{k}", json={"name": "Ana B", "color": "#ff0000", "card_gb": 16})
    assert [(x["name"], x["card_gb"]) for x in client.get("/api/kids").json()] == [("Ana B", 16)]
    client.delete(f"/api/kids/{k}")
    assert client.get("/api/kids").json() == []


def test_selecting_an_album_puts_its_tracks_and_cover_in_the_manifest(client, scan):
    library(scan)
    k = kid(client)
    client.post(f"/api/kids/{k}/selection", json={"add_albums": [album_id(client, "Gold")]})
    assert dests(client, k) == ["Abba/Gold (1992)/01 - Song 1.mp3", "Abba/Gold (1992)/folder.jpg",
                                "Abba/Gold (1992)/02 - Song 2.mp3", "Abba/Gold (1992)/03 - Song 3.mp3"]


def test_selections_are_per_kid(client, scan):
    library(scan)
    a, b = kid(client, "Ana"), kid(client, "Ben")
    client.post(f"/api/kids/{a}/selection", json={"add_albums": [album_id(client, "Gold")]})
    assert dests(client, b) == []


def test_single_tracks_can_be_picked(client, scan):
    library(scan)
    k = kid(client)
    t = client.get(f"/api/albums/{album_id(client, 'Gold')}").json()["tracks"][1]["id"]
    client.post(f"/api/kids/{k}/selection", json={"add_tracks": [t]})
    assert [d for d in dests(client, k) if d.endswith(".mp3")] == ["Abba/Gold (1992)/02 - Song 2.mp3"]


def test_picking_whole_album_replaces_individual_track_picks(client, scan):
    library(scan)
    k = kid(client)
    gold = album_id(client, "Gold")
    t = client.get(f"/api/albums/{gold}").json()["tracks"][0]["id"]
    client.post(f"/api/kids/{k}/selection", json={"add_tracks": [t]})
    sel = client.post(f"/api/kids/{k}/selection", json={"add_albums": [gold]}).json()
    assert sel == {"albums": [gold], "tracks": []}


def test_hidden_albums_disappear_from_browse_and_card(client, scan):
    library(scan)
    k = kid(client)
    gold = album_id(client, "Gold")
    client.post(f"/api/kids/{k}/selection", json={"add_albums": [gold]})
    client.post(f"/api/kids/{k}/hidden", json={"album_ids": [gold], "hidden": True})
    assert [a["album"] for a in client.get(f"/api/albums?kid={k}").json()] == ["Odelay"]
    assert dests(client, k) == []
    # grown-ups still see everything
    assert len(client.get("/api/albums").json()) == 2


def test_search_matches_artist_album_or_song(client, scan):
    library(scan)
    for q, want in [("abba", ["Gold"]), ("odel", ["Odelay"]), ("haircut", ["Odelay"])]:
        assert [a["album"] for a in client.get(f"/api/albums?q={q}").json()] == want


def test_duplicate_card_paths_get_numbered(client, scan):
    make_track("D/Dup/Live (2000)/a.flac", {"albumartist": "Dup", "album": "Live", "date": "2000", "title": "Song", "tracknumber": 1})
    make_track("D/Dup/Live (2000)/b.flac", {"albumartist": "Dup", "album": "Live", "date": "2000", "title": "Song", "tracknumber": 1})
    scan()
    k = kid(client)
    client.post(f"/api/kids/{k}/selection", json={"add_albums": [album_id(client, "Live")]})
    mp3s = [d for d in dests(client, k) if d.endswith(".mp3")]
    assert sorted(mp3s) == ["Dup/Live (2000)/01 - Song (2).mp3", "Dup/Live (2000)/01 - Song.mp3"]


def test_unconverted_tracks_are_estimated_and_marked_not_ready(client, scan):
    library(scan)
    k = kid(client)
    client.post(f"/api/kids/{k}/selection", json={"add_albums": [album_id(client, "Odelay")]})
    f = next(f for f in client.get(f"/api/kids/{k}/manifest").json()["files"] if f["dest"].endswith(".mp3"))
    assert f["ready"] is False and f["size"] > 0


def test_downloading_a_track_converts_it(client, scan):
    library(scan)
    k = kid(client)
    client.post(f"/api/kids/{k}/selection", json={"add_albums": [album_id(client, "Odelay")]})
    f = next(f for f in client.get(f"/api/kids/{k}/manifest").json()["files"] if f["dest"].endswith(".mp3"))
    r = client.get(f["url"])
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content[:3] == b"ID3"
    f2 = next(x for x in client.get(f"/api/kids/{k}/manifest").json()["files"] if x["dest"] == f["dest"])
    assert f2["ready"] is True and f2["size"] == len(r.content)


def test_static_files_are_served_but_cannot_escape_the_folder(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import importlib
    from stowaway import config
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("APP")
    (tmp_path / "favicon.ico").write_bytes(b"ICO")
    monkeypatch.setattr(config, "STATIC_DIR", tmp_path)
    import stowaway.main as m
    m = importlib.reload(m)
    with TestClient(m.app) as c:
        assert c.get("/favicon.ico").content == b"ICO"
        assert c.get("/some/page").text == "APP"
        assert c.get("/..%2F..%2Fconftest.py").text == "APP"


def test_grown_ups_can_clear_the_cache(client, scan):
    from stowaway import transcoder
    library(scan)
    k = kid(client)
    client.post(f"/api/kids/{k}/selection", json={"add_albums": [album_id(client, "Odelay")]})
    f = next(f for f in client.get(f"/api/kids/{k}/manifest").json()["files"] if f["dest"].endswith(".mp3"))
    client.get(f["url"])
    assert client.get("/api/status").json()["cache_gb"] >= 0 and any(transcoder.MP3_DIR.iterdir())

    r = client.post("/api/admin/clear-cache").json()
    assert r["removed"] == 1 and r["freed_bytes"] > 0
    assert not any(transcoder.MP3_DIR.glob("*.mp3"))
    f2 = next(x for x in client.get(f"/api/kids/{k}/manifest").json()["files"] if x["dest"] == f["dest"])
    assert f2["ready"] is False
    assert transcoder.queued() >= 1  # selected tracks are queued to convert again


def test_cover_size_zero_leaves_folder_jpg_off_the_card_but_keeps_app_thumbnails(client, scan, monkeypatch):
    from conftest import MUSIC, jpeg
    from stowaway import config
    (MUSIC / "B/Beck/Odelay (1996)").mkdir(parents=True)
    (MUSIC / "B/Beck/Odelay (1996)/cover.jpg").write_bytes(jpeg(400))
    library(scan)
    monkeypatch.setattr(config, "ART_SIZE", 0)
    k = kid(client)
    aid = album_id(client, "Odelay")
    client.post(f"/api/kids/{k}/selection", json={"add_albums": [aid]})
    assert not any(d.endswith("folder.jpg") for d in dests(client, k))
    assert client.get(f"/api/art/{aid}").status_code == 200
