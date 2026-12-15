#!/bin/bash
# Puts an older version of the site live again. Installed as /usr/local/bin/biashara-rollback.
#   biashara-rollback                  list the last releases
#   biashara-rollback <version>        show what would happen, change nothing
#   biashara-rollback <version> --yes  do it
# Member data is kept. Only database columns and tables that the older version does not know are removed.
# Explained in deploy/ROLLBACK.md.
set -euo pipefail

APP_DIR=${APP_DIR:-/var/www/biashara_bridges}
VENV=${VENV:-$APP_DIR/venv}
RELEASES=${RELEASES:-/var/log/biashara-releases.log}
SERVICES=${SERVICES-"gunicorn celery celerybeat"}
SITE=${SITE-https://biasharabridges.com/login/}
BACKUP=${BACKUP:-/usr/local/bin/biashara-backup}
app() { su - biashara -c "cd $APP_DIR && source $VENV/bin/activate && $1"; }

current=$(app "git rev-parse --short=8 HEAD")
if [ $# -eq 0 ]; then
    echo "Live now: $current"
    tail -n 10 "$RELEASES" 2>/dev/null || true
    echo "Versions you can go back to:"
    app "git log -10 --format='%h %ad %s' --date=format:'%Y-%m-%d %H:%M' HEAD~1"
    exit 0
fi

[[ $1 =~ ^[0-9a-f]{7,40}$ ]] || { echo "Not a version: $1"; exit 1; }
target=$(app "git rev-parse --verify --quiet --short=8 $1^{commit}") || { echo "Unknown version: $1"; exit 1; }
[ "$target" != "$current" ] || { echo "$target is already live."; exit 0; }
app "git merge-base --is-ancestor $target HEAD" || { echo "$target is not an older version of the live one."; exit 1; }
[ -z "$(app 'git status --porcelain --untracked-files=no')" ] || { echo "Files were changed on the server. Check 'git status' first."; exit 1; }

# The last migration of each app in the older version
undo=()
for app_name in $(app "git diff --name-only --diff-filter=A $target HEAD -- '*/migrations/0*.py'" | cut -d/ -f1 | sort -u); do
    last=$(app "git ls-tree --name-only $target $app_name/migrations/" | grep -oE '/0[0-9]{3}_[^/]+\.py$' | sort | tail -1 | sed 's|^/||; s|\.py$||')
    undo+=("$app_name ${last:-zero}")
done

echo "Live now:  $current"
echo "Back to:   $(app "git log -1 --format='%h %s' $target")"
echo "Removes:   $(app "git rev-list --count $target..HEAD") commit(s)"
if [ ${#undo[@]} -gt 0 ]; then
    echo "Database changes to undo:"
    for step in "${undo[@]}"; do
        echo "  $step"
        app "python manage.py migrate $step --plan" | grep -E '^ +|Undo' | grep -v INFO | sed 's/^/    /' || true
    done
fi
if [ "${2:-}" != "--yes" ]; then
    echo "Nothing was changed. To do it: biashara-rollback $target --yes"
    exit 0
fi

echo "==> Backup"
$BACKUP

echo "==> Undoing database changes"
for step in ${undo[@]+"${undo[@]}"}; do app "python manage.py migrate $step --noinput"; done

echo "==> Restoring the code of $target"
app "git reset --hard $target"
app "pip install -q -r requirements.txt && pip check"
app "python manage.py collectstatic --noinput" | tail -1
for service in $SERVICES; do systemctl restart "$service"; done
echo "$(date '+%Y-%m-%d %H:%M') ROLLBACK $current -> $target" >> "$RELEASES"

if [ -n "$SITE" ]; then
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        code=$(curl -s -o /dev/null -w '%{http_code}' "$SITE" || true)
        [ "$code" = 200 ] && break
        sleep 2
    done
    echo "Site answers: $code"
    [ "$code" = 200 ] || exit 1
fi
echo "Live version: $target. The next biashara-deploy puts the newest version of Main live again,"
echo "so correct or revert the faulty change on GitHub first."
