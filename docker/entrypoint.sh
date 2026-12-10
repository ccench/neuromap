#!/bin/sh
set -e
case "$1" in
  migrate) exec flask db upgrade ;;
  web) exec gunicorn "neuromap:create_app()" --bind 0.0.0.0:8000 --worker-class gthread \
         --workers 2 --threads 8 --timeout 120 --access-logfile - ;;
  *) exec "$@" ;;
esac
