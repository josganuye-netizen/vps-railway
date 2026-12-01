#!/bin/bash
if [ "$CONTAINER_MODE" = "vps" ]; then
    WEB_USER="${WEB_USER:-root}"
    WEB_PASS="${WEB_PASS:-admin123}"
    PORT="${PORT:-8080}"
    echo "root:${WEB_PASS}" | chpasswd
    exec ttyd -p "$PORT" -W -c "${WEB_USER}:${WEB_PASS}" bash
else
    exec python3 /app/app.py
fi
