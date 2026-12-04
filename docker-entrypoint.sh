#!/bin/sh
set -e

python manage.py migrate --noinput
# Upsert, so it's safe on every start and picks up a new price sheet.
python manage.py load_stations

exec "$@"
