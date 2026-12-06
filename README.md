# Stowaway

Kids pick music from a FLAC library on your home server. Stowaway turns it into tidy MP3s with artwork and copies them to a basic MP3 player's SD card, straight from the browser.

- **Server**: one Docker container (FastAPI app with ffmpeg), for example on Unraid. The music share is mounted read-only.
- **Card copy**: Edge or Chrome writes to the SD card using the File System Access API, which only works over HTTPS.
- **HTTPS and access come from Tailscale**: the container joins your tailnet and Tailscale Serve gives it a trusted certificate at `https://stowaway.<your-tailnet>.ts.net`. Only devices on your tailnet can reach it, and nothing is exposed to the internet.

## Card layout

```
Artist/Album (Year)/01 - Title.mp3     (multi-disc: 1-01 - Title.mp3)
Artist/Album (Year)/folder.jpg
.kidsync.json                          (Stowaway's record of what it put on the card)
```

MP3s are LAME V2 VBR (about 190 kbps) with ID3v2.3 tags and ≤500 px baseline JPEG art embedded. Names are FAT32-safe and ASCII-punctuated. Syncing makes the card match the kid's selection, and only files listed in `.kidsync.json` are ever deleted.

The library expects `Artist/Album (Year)/NN - Title.ext` folders (letter folders above them are fine). Tags win, and folder names fill gaps. FLAC, MP3, M4A, AIFF and WAV are supported.

## One-time setup

You need a Tailscale account with **MagicDNS** and **HTTPS certificates** turned on (Tailscale admin console → DNS). Every PC the kids sync from needs Tailscale installed and signed in to your tailnet.

### 1. Install on Unraid (template, Unraid 7+)
Download the template into Unraid's user templates folder:

```sh
wget -O /boot/config/plugins/dockerMan/templates-user/my-Stowaway.xml   https://raw.githubusercontent.com/pgillespie84/stowaway/main/unraid/stowaway.xml
```

Docker tab → Add Container → Template: *Stowaway*. Set `/music` to your library. Then, in the same form:

1. Turn on **Use Tailscale** and set the Tailscale hostname to `stowaway`.
2. Turn on **Tailscale Serve** for the **Web Interface** port (8000), with HTTPS.
3. Apply, then follow the sign-in link in the container log to add it to your tailnet.

Every app setting below appears in the template; drop-downs cover the fixed choices, and "Show more settings" reveals the advanced ones.

### 1 (alternative). Docker Compose
Create an auth key in the Tailscale admin console (Settings → Keys), then `cp .env.example .env`, fill in `TS_AUTHKEY` and `MUSIC_PATH`, and run `docker compose up -d`. A Tailscale sidecar joins the tailnet as `stowaway` and serves the app over HTTPS ([docker/serve.json](docker/serve.json)). Stowaway shares its network, so it isn't reachable any other way.

### 2. Open it
On a PC with Tailscale, open **https://stowaway.&lt;your-tailnet&gt;.ts.net** in Edge or Chrome. The first library scan takes a while on a large library. Watch it under *Grown-ups*.

The image `ghcr.io/pgillespie84/stowaway` is built by GitHub Actions on every push to `main`, after the tests pass.

### 3. Make profiles
*Grown-ups* → add each kid with a colour and their SD card size.

## Using it
1. Pick your name and tap **+** on albums (or open an album to pick songs). **+ all** adds an artist.
2. Songs start converting on the server right away (yellow dot → green in *My card*).
3. Insert the SD card, click **Put on my card**, and choose the card's drive. Check the add/remove summary and click **Go!**

## Settings
| Variable | Default | |
|---|---|---|
| `STOWAWAY_BITRATE` | 192 | MP3 constant bitrate in kbps (128, 160, 192, 256, 320). Always CBR, since basic players often skip VBR files |
| `STOWAWAY_ART_SIZE` | 240 | max cover size in px; 0 = no cover art. Changing it re-tags songs on the next sync |
| `STOWAWAY_CACHE_CAP_GB` | 100 | MP3 cache size; oldest unselected songs are removed first |
| `STOWAWAY_WORKERS` | 4 | parallel conversions |
| `STOWAWAY_RESCAN_HOUR` | 3 | nightly rescan hour |
| `TZ` | UTC | timezone |
| `PUID` / `PGID` / `UMASK` | 99 / 100 / 000 | file ownership in `/config` |

In `.env` for Compose, the `STOWAWAY_` prefix is dropped (for example `BITRATE`), and `TS_AUTHKEY` / `TS_HOSTNAME` configure the Tailscale sidecar.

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
