"""
Delete unverified user accounts that are almost certainly bots.

An account is eligible for deletion when ALL of the following are true:
  - is_active = False (email never verified)
  - date_joined is older than --days (default 7)
  - last_login IS NULL (never actually logged in)
  - is_staff = False AND is_superuser = False

Defaults to dry-run. Pass --delete to actually remove.
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone


class Command(BaseCommand):
    help = "Delete unverified (bot) user accounts"

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=7,
            help="Delete inactive accounts older than this many days (default: 7)",
        )
        parser.add_argument(
            "--delete",
            action="store_true",
            help="Actually perform the deletion. Without this flag, runs dry-run.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Show only the first N candidates in dry-run output",
        )

    def handle(self, *args, **options):
        days = options["days"]
        do_delete = options["delete"]
        limit = options["limit"]

        cutoff = timezone.now() - timedelta(days=days)

        qs = User.objects.filter(
            is_active=False,
            date_joined__lt=cutoff,
            last_login__isnull=True,
            is_staff=False,
            is_superuser=False,
            transactions__isnull=True,  # payment records are kept
        )

        count = qs.count()

        self.stdout.write(self.style.WARNING(f"Cutoff date: {cutoff.date()}"))
        self.stdout.write(f"Candidates for deletion: {count}")

        if count == 0:
            self.stdout.write(self.style.SUCCESS("Nothing to delete."))
            return

        sample = qs.order_by("date_joined")
        if limit:
            sample = sample[:limit]

        self.stdout.write("")
        for u in sample:
            self.stdout.write(
                f"  id={u.id:>5}  {u.username!r:<42}  {u.email!r:<50}  joined={u.date_joined.date()}"
            )

        if not do_delete:
            self.stdout.write("")
            self.stdout.write(
                self.style.WARNING(
                    "Dry-run mode. Re-run with --delete to actually remove these accounts."
                )
            )
            return

        with transaction.atomic():
            deleted_ids = list(qs.values_list("id", flat=True))
            deleted_count, _ = qs.delete()

        self.stdout.write("")
        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {deleted_count} rows across all cascaded models "
                f"({len(deleted_ids)} users)."
            )
        )
