#!/bin/sh
# Runs Stowaway as PUID:PGID on plain HTTP. HTTPS (needed for writing to SD cards)
# comes from Tailscale Serve in front of this port.
set -e

umask "${UMASK:-000}"
mkdir -p "$STOWAWAY_DATA"
chown -R "$PUID:$PGID" "$STOWAWAY_DATA" 2>/dev/null || echo "warning: could not chown $STOWAWAY_DATA"

exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups \
  uvicorn stowaway.main:app --host 0.0.0.0 --port "$HTTP_PORT" --app-dir /app
