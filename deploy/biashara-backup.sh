#!/bin/bash
# Daily backup of Biashara Bridges: database, uploaded files and settings.
# Installed as /usr/local/bin/biashara-backup and run by biashara-backup.timer.
#   biashara-backup              make a backup
#   biashara-backup restore-test restore the newest one into a scratch database and compare it
# Keeps 14 daily and 8 weekly (Sunday) copies. Readable by root only: it holds member data.
set -euo pipefail
umask 077

DB=biashara_bridges
APP=/var/www/biashara_bridges
DEST=/root/backups/biashara
COUNTS="select (select count(*) from auth_user), (select count(*) from kyc_kycdocument),
               (select count(*) from payments_transaction), (select coalesce(sum(balance),0) from payments_wallet)"
pg() { (cd / && sudo -u postgres "$@"); }

keep_newest() {  # folder, number to keep
    find "$1" -mindepth 1 -maxdepth 1 -name '2*' | sort | head -n -"$2" | xargs -r rm -rf
}

backup() {
    local name
    name=$(date +%Y-%m-%d_%H%M%S)
    mkdir -p "$DEST/daily" "$DEST/weekly"
    tmp="$DEST/daily/.$name.partial"
    mkdir "$tmp"
    trap 'rm -rf "$tmp"' EXIT
    pg psql "$DB" -Atc "$COUNTS" > "$tmp/counts.txt"
    pg pg_dump -Fc "$DB" > "$tmp/db.dump"
    pg_restore --list "$tmp/db.dump" > /dev/null          # refuse an unreadable dump
    tar -C "$APP" -czf "$tmp/media.tar.gz" media
    cp "$APP/.env" "$tmp/env"
    (cd "$tmp" && sha256sum db.dump media.tar.gz env > SHA256SUMS)
    mv "$tmp" "$DEST/daily/$name"
    trap - EXIT
    if [ "$(date +%u)" = 7 ]; then cp -al "$DEST/daily/$name" "$DEST/weekly/$name"; fi
    keep_newest "$DEST/daily" 14
    keep_newest "$DEST/weekly" 8
    echo "OK $name $(du -sh "$DEST/daily/$name" | cut -f1)"
}

restore_test() {
    local last got
    scratch=biashara_restore_test   # global: the EXIT trap still needs it
    last=$(ls -1d "$DEST"/daily/2* | tail -1)
    (cd "$last" && sha256sum --quiet -c SHA256SUMS)
    pg dropdb --if-exists "$scratch"
    pg createdb "$scratch"
    trap 'pg dropdb --if-exists "$scratch"' EXIT
    pg pg_restore --no-owner --exit-on-error -d "$scratch" < "$last/db.dump"
    got=$(pg psql "$scratch" -Atc "$COUNTS")
    [ "$got" = "$(cat "$last/counts.txt")" ] || { echo "FAILED $last: $got"; exit 1; }
    tar -tzf "$last/media.tar.gz" > /dev/null
    echo "OK restore of $(basename "$last"): users, KYC documents, payments, wallet total = $got"
}

case "${1:-backup}" in
    backup) backup ;;
    restore-test) restore_test ;;
    *) echo "usage: $0 [backup|restore-test]" >&2; exit 2 ;;
esac
