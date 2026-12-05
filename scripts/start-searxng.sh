#!/usr/bin/env bash
SERVICE=searxng
source "${OWUI_HOME:-/opt/owui}/scripts/lib.sh"
exec 2>&1
install -d -m 750 -o root -g searxng /run/searxng
sed "s/__SECRET_KEY__/$(read_secret searxng-secret)/" "$OWUI_HOME/config/searxng/settings.yml" > /run/searxng/settings.yml
chown root:searxng /run/searxng/settings.yml && chmod 640 /run/searxng/settings.yml
cd /opt/searxng
exec setpriv --reuid=searxng --regid=searxng --init-groups env -i PATH=/opt/venvs/searxng/bin:/usr/bin:/bin LANG=C.UTF-8 HOME=/tmp \
  SEARXNG_SETTINGS_PATH=/run/searxng/settings.yml PYTHONPATH=/opt/searxng \
  GRANIAN_INTERFACE=wsgi GRANIAN_HOST=127.0.0.1 GRANIAN_PORT=8888 GRANIAN_WEBSOCKETS=false GRANIAN_BLOCKING_THREADS=4 \
  /opt/venvs/searxng/bin/granian searx.webapp:app
