import os
from pathlib import Path

MUSIC_ROOT = Path(os.environ.get("STOWAWAY_MUSIC", "/music"))
DATA_DIR = Path(os.environ.get("STOWAWAY_DATA", "/data"))
CACHE_DIR = Path(os.environ.get("STOWAWAY_CACHE", str(DATA_DIR / "cache")))
CACHE_CAP_GB = float(os.environ.get("STOWAWAY_CACHE_CAP_GB", "100"))
WORKERS = int(os.environ.get("STOWAWAY_WORKERS", "4"))
# start conversion workers, nightly rescan and first scan on startup (tests turn this off)
BACKGROUND = os.environ.get("STOWAWAY_BACKGROUND", "1") != "0"
RESCAN_HOUR = int(os.environ.get("STOWAWAY_RESCAN_HOUR", "3"))  # nightly rescan, local hour
STATIC_DIR = Path(os.environ.get("STOWAWAY_STATIC", str(Path(__file__).parent / "static")))

# LAME VBR quality: 2 is roughly 190 kbps. Used to estimate sizes before conversion.
LAME_Q = os.environ.get("STOWAWAY_LAME_Q", "2")
EST_KBPS = {"0": 245, "1": 225, "2": 190, "3": 175, "4": 165, "5": 130, "6": 115}.get(LAME_Q, 190)
ART_SIZE = int(os.environ.get("STOWAWAY_ART_SIZE", "500"))

AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".aif", ".aiff", ".wav"}
ART_NAMES = ["cover", "folder", "front", "album", "albumart"]
ART_EXTS = [".jpg", ".jpeg", ".png"]

DB_PATH = DATA_DIR / "stowaway.db"
