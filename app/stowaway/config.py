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

# Constant-bitrate MP3 (kbps). Basic players often skip VBR files, so everything is CBR.
BITRATE = int(os.environ.get("STOWAWAY_BITRATE", "192"))
ART_SIZE = int(os.environ.get("STOWAWAY_ART_SIZE", "240"))

AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".aif", ".aiff", ".wav"}
ART_NAMES = ["cover", "folder", "front", "album", "albumart"]
ART_EXTS = [".jpg", ".jpeg", ".png"]

DB_PATH = DATA_DIR / "stowaway.db"
