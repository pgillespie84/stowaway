#!/bin/sh
# Runs Stowaway as PUID:PGID. Starts the built-in Caddy for HTTPS only when
# STOWAWAY_HOST and CF_API_TOKEN are set; otherwise serve plain HTTP and put
# your own reverse proxy (SWAG, NPM, ...) in front.
set -e

umask "${UMASK:-022}"
mkdir -p "$STOWAWAY_DATA/caddy"
chown -R "$PUID:$PGID" "$STOWAWAY_DATA" 2>/dev/null || echo "warning: could not chown $STOWAWAY_DATA"

run() { exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"; }

if [ -n "$STOWAWAY_HOST" ] && [ -n "$CF_API_TOKEN" ]; then
  echo "Built-in HTTPS on https://$STOWAWAY_HOST:$HTTPS_PORT"
  export XDG_DATA_HOME="$STOWAWAY_DATA/caddy" XDG_CONFIG_HOME="$STOWAWAY_DATA/caddy"
  setpriv --reuid="$PUID" --regid="$PGID" --clear-groups \
    caddy run --config /etc/caddy/Caddyfile --adapter caddyfile &
else
  echo "Built-in HTTPS off (set STOWAWAY_HOST and CF_API_TOKEN to enable). HTTP on port $HTTP_PORT."
fi

run uvicorn stowaway.main:app --host 0.0.0.0 --port "$HTTP_PORT" --app-dir /app
