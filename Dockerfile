FROM node:22-alpine AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY docker/entrypoint.sh /entrypoint.sh
COPY app/stowaway ./stowaway
COPY --from=web /web/dist ./stowaway/static
RUN chmod +x /entrypoint.sh

# Unraid convention: nobody:users. HTTPS comes from Tailscale Serve in front of HTTP_PORT.
ENV STOWAWAY_MUSIC=/music STOWAWAY_DATA=/config PUID=99 PGID=100 UMASK=000 \
    HTTP_PORT=8000 PYTHONUNBUFFERED=1
EXPOSE 8000
VOLUME ["/config"]
ENTRYPOINT ["/entrypoint.sh"]
