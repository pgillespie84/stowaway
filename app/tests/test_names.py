"""Card file names must be safe on FAT32 and readable on cheap player fonts."""
from stowaway.main import album_dir, safe, track_name


def test_illegal_fat32_characters_are_replaced():
    assert safe('AC/DC: "Back" <in> Black?*|') == "AC_DC_ _Back_ _in_ Black___"


def test_typographic_punctuation_is_flattened_to_ascii():
    assert safe("Kiss Me, I’m “Here” – Live…") == "Kiss Me, I'm 'Here' - Live"


def test_long_names_are_truncated_without_trailing_dot_or_space():
    s = safe("a" * 58 + ". b", limit=60)
    assert len(s) <= 60 and not s.endswith((".", " "))


def test_empty_name_becomes_unknown():
    assert safe("") == "Unknown" and safe("...") == "Unknown"


def test_album_dir_includes_year_when_known():
    assert album_dir({"albumartist": "Adele", "album": "25", "year": "2015"}) == "Adele/25 (2015)"
    assert album_dir({"albumartist": "Adele", "album": "25", "year": None}) == "Adele/25"


def test_track_name_zero_pads_and_prefixes_disc_only_for_multi_disc():
    t = {"tracknum": 3, "discnum": 2, "title": "Song"}
    assert track_name(t, multi_disc=False) == "03 - Song.mp3"
    assert track_name(t, multi_disc=True) == "2-03 - Song.mp3"


def test_track_without_number_still_gets_a_name():
    assert track_name({"tracknum": None, "discnum": None, "title": "Intro"}, False) == "00 - Intro.mp3"
