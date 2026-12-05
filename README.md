# Stowaway

Kids pick music from a FLAC library on your home server. Stowaway turns it into tidy MP3s with artwork and copies them to a basic MP3 player's SD card, straight from the browser.

- **Server**: a Docker Compose stack (FastAPI app with ffmpeg, plus Caddy for HTTPS), for example on Unraid. The music share is mounted read-only.
- **Card copy**: Edge or Chrome on any home PC writes to the SD card using the File System Access API, which only works over HTTPS. That's why Caddy is in the stack.
- **Local only**: nothing is exposed to the internet. Cloudflare is used only to get a real certificate through a DNS challenge.

## Card layout

```
Artist/Album (Year)/01 - Title.mp3     (multi-disc: 1-01 - Title.mp3)
Artist/Album (Year)/folder.jpg
.kidsync.json                          (Stowaway's record of what it put on the card)
```

MP3s are LAME V2 VBR (about 190 kbps) with ID3v2.3 tags and ≤500 px baseline JPEG art embedded. Names are FAT32-safe and ASCII-punctuated. Syncing makes the card match the kid's selection, and only files listed in `.kidsync.json` are ever deleted.

The library expects `Artist/Album (Year)/NN - Title.ext` folders (letter folders above them are fine). Tags win, and folder names fill gaps. FLAC, MP3, M4A, AIFF and WAV are supported.

## One-time setup

You need a domain on Cloudflare. Below, `stowaway.example.com` stands in for the name you pick.

### 1. Cloudflare API token
Cloudflare dashboard → My Profile → API Tokens → Create Token → "Edit zone DNS" template, limited to your domain. Caddy uses it only to create a temporary TXT record that proves you own the domain.

### 2. Point the name at your server (DNS)
- In Cloudflare DNS, add an **A record**: name `stowaway`, value **your server's LAN IP** (for example `192.168.x.x`), proxy status **DNS only (grey cloud)**.

This only reveals a private address that is unreachable from outside your network. If it doesn't resolve at home afterwards (some routers block private answers, called "DNS rebind protection"), add a host override for `stowaway.example.com` → your server's LAN IP in the router's or Pi-hole's DNS settings instead.

### 3. Deploy

**Unraid (template):** download the template into Unraid's user templates folder, then add the container from it:

```sh
wget -O /boot/config/plugins/dockerMan/templates-user/my-Stowaway.xml \
  https://raw.githubusercontent.com/pgillespie84/stowaway/main/unraid/stowaway.xml
```

Docker tab → Add Container → Template: *Stowaway*. Set `/music` to your library and fill in `STOWAWAY_HOST` and `CF_API_TOKEN`. Every setting below appears in the template; drop-downs cover the fixed choices, and "Show more settings" reveals the advanced ones.

**Docker Compose:** `cp .env.example .env`, fill it in, then `docker compose up -d`.

The image `ghcr.io/pgillespie84/stowaway` is built by GitHub Actions on every push to `main`.

**HTTPS:** with `STOWAWAY_HOST` and `CF_API_TOKEN` set, the built-in Caddy serves **https://stowaway.example.com:8443** (8443 because Unraid's own UI usually owns 443). Already run SWAG, Nginx Proxy Manager or similar? Leave both empty and proxy to the Web Interface port (8000) instead. The first library scan takes a while on a large library. Watch it under *Grown-ups*.

### 4. Make profiles
*Grown-ups* → add each kid with a colour and their SD card size.

## Using it
1. Pick your name and tap **+** on albums (or open an album to pick songs). **+ all** adds an artist.
2. Songs start converting on the server right away (yellow dot → green in *My card*).
3. Insert the SD card, click **Put on my card**, and choose the card's drive. Check the add/remove summary and click **Go!**

## Settings
| Variable | Default | |
|---|---|---|
| `STOWAWAY_HOST` | — | hostname for built-in HTTPS |
| `CF_API_TOKEN` | — | Cloudflare DNS token for the certificate |
| `STOWAWAY_LAME_Q` | 2 | MP3 VBR level (0 best … 6 smallest) |
| `STOWAWAY_ART_SIZE` | 500 | max cover size in px |
| `STOWAWAY_CACHE_CAP_GB` | 100 | MP3 cache size; oldest unselected songs are removed first |
| `STOWAWAY_WORKERS` | 4 | parallel conversions |
| `STOWAWAY_RESCAN_HOUR` | 3 | nightly rescan hour |
| `TZ` | UTC | timezone |
| `PUID` / `PGID` / `UMASK` | 99 / 100 / 000 | file ownership in `/config` |

In `.env` for Compose, the `STOWAWAY_` prefix is dropped (for example `LAME_Q`).

## Developing
```sh
cd app && pip install -r requirements.txt
STOWAWAY_MUSIC=/path/to/music STOWAWAY_DATA=./data uvicorn stowaway.main:app --reload
cd web && npm install && npm run dev   # http://localhost:5173 (localhost counts as secure)
```
Needs `ffmpeg` on PATH.

### Tests
New behaviour and bug fixes start with a failing test.

```sh
cd app && pip install -r requirements-dev.txt && python -m pytest   # server: real 1-second audio files made with ffmpeg
cd web && npm test                                                    # card sync, against an in-memory fake SD card
```

GitHub Actions runs both on every push and pull request. The Docker image is only published when they pass.
