# Going back to an older version

Use this when a new release breaks the site and the cause is not found within a few minutes.

## 1. See the versions

```bash
ssh root@167.86.90.106 biashara-rollback
```

It shows the live version, the last releases and the versions you can go back to.

## 2. See what would happen

```bash
ssh root@167.86.90.106 biashara-rollback c9bed1fe
```

Nothing changes yet. Read the list "Database changes to undo". A column or table that the older version does not
know is removed together with what was saved in it since the release. Everything else is kept: members, payments,
wallets, documents.

## 3. Go back

```bash
ssh root@167.86.90.106 biashara-rollback c9bed1fe --yes
```

The command makes a backup, undoes the database changes, restores the older code and packages, restarts the site and
checks that it answers. It stops at the first error. The site is slow or away for less than a minute.

Do not go back further than `c9bed1fe` unless you must: in older versions staff and members cannot open private files
(KYC documents, CVs), because the web server keeps those closed.

## 4. Afterwards

* Open the home page, log in, open the wallet, and open one KYC document as staff.
* The next `biashara-deploy` puts the newest version of `Main` live again. Correct the fault on GitHub first, or undo
  the faulty commit with `git revert`.
* Write in the tracker (sheet 44) which version went back, when and why.

## When the data itself is damaged

Going back to older code does not repair wrong data. Restore a backup only when the data is wrong, because everything
members did after that backup is lost, payments included. Compare with Pesapal afterwards.

```bash
ls /root/backups/biashara/daily                       # choose one
B=/root/backups/biashara/daily/2026-12-14_112348
(cd $B && sha256sum -c SHA256SUMS)                     # the files are complete
biashara-backup                                       # keep the present state too
systemctl stop gunicorn.socket gunicorn celery celerybeat

cd / && sudo -u postgres psql -c 'ALTER DATABASE biashara_bridges RENAME TO biashara_damaged'
sudo -u postgres createdb -O "$(sudo -u postgres psql -Atc "select pg_get_userbyid(datdba) from pg_database where datname='biashara_damaged'")" biashara_bridges
sudo -u postgres pg_restore -d biashara_bridges < $B/db.dump

# Only if uploaded files are missing: adds them, deletes nothing
tar -xzf $B/media.tar.gz -C /var/www/biashara_bridges --skip-old-files

systemctl start gunicorn.socket gunicorn celery celerybeat
```

The damaged database stays as `biashara_damaged` until you delete it. If the backup is older than the live code, run
`biashara-deploy` at the end so that the database gets the newest changes.

## Practice

The rollback was tested on 14 December 2026 on a copy of the site with its own database. Repeat the test before the
real launch and after every change to these scripts.
