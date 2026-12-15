#!/bin/bash
# Puts the newest version of Main live. Installed as /usr/local/bin/biashara-deploy.
# Makes a backup first, records every release and checks the site at the end.
# Going back: biashara-rollback (see deploy/ROLLBACK.md).
set -euo pipefail

APP_DIR=${APP_DIR:-/var/www/biashara_bridges}
VENV=${VENV:-$APP_DIR/venv}
RELEASES=${RELEASES:-/var/log/biashara-releases.log}
SERVICES=${SERVICES-"gunicorn celery celerybeat"}
SITE=${SITE-https://biasharabridges.com/login/}
app() { su - biashara -c "cd $APP_DIR && source $VENV/bin/activate && $1"; }

echo "==> Backup"
/usr/local/bin/biashara-backup

before=$(app "git rev-parse HEAD")
echo "==> Pulling latest from origin/Main"
app "git pull --ff-only origin Main"

echo "==> Installing requirements"
app "pip install -q -r requirements.txt && pip check"

echo "==> Running migrations"
app "python manage.py migrate --noinput"

echo "==> Collecting static"
app "python manage.py collectstatic --noinput"

echo "==> Restarting ${SERVICES:-nothing}"
for service in $SERVICES; do systemctl restart "$service"; done

after=$(app "git rev-parse HEAD")
echo "$(date '+%Y-%m-%d %H:%M') deploy ${before:0:8} -> ${after:0:8} $(app "git log -1 --format=%s")" >> "$RELEASES"

if [ -n "$SITE" ]; then
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        code=$(curl -s -o /dev/null -w '%{http_code}' "$SITE" || true)
        [ "$code" = 200 ] && break
        sleep 2
    done
    if [ "$code" != 200 ]; then
        echo "!! The site answers $code. To go back: biashara-rollback ${before:0:8}"
        exit 1
    fi
fi

echo "==> Done. Status:"
for service in $SERVICES; do echo "$service: $(systemctl is-active "$service")"; done
echo "Live version: ${after:0:8}"
