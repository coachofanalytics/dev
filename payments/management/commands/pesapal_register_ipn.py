"""
Register this site's Pesapal IPN URL and print the ipn_id for PESAPAL_IPN_ID.

    python manage.py pesapal_register_ipn
    python manage.py pesapal_register_ipn --url https://biasharabridges.com/payments/webhooks/pesapal/

Run once per environment (sandbox / live) after the keys are in .env.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from payments.services.pesapal_service import PesapalError, PesapalGateway


class Command(BaseCommand):
    help = "Register the Pesapal IPN URL and print the ipn_id to put in PESAPAL_IPN_ID"

    def add_arguments(self, parser):
        parser.add_argument("--url", help="IPN URL (default: SITE_URL + the pesapal_ipn route)")
        parser.add_argument(
            "--type", default="POST", choices=["POST", "GET"], help="IPN notification type"
        )

    def handle(self, *args, **options):
        url = options["url"] or settings.SITE_URL.rstrip("/") + reverse("payments:pesapal_ipn")
        if not url.startswith("https://"):
            raise CommandError(f"Pesapal needs a public https IPN URL, got {url}")

        gateway = PesapalGateway.from_settings()
        if not gateway.validate_config():
            raise CommandError("Set PESAPAL_CONSUMER_KEY and PESAPAL_CONSUMER_SECRET first")

        try:
            existing = gateway.list_ipns()
        except PesapalError as exc:
            raise CommandError(str(exc))
        for ipn in existing:
            if ipn.get("url") == url and ipn.get("ipn_id"):
                self.stdout.write(self.style.WARNING(f"{url} is already registered."))
                self.stdout.write(f"PESAPAL_IPN_ID={ipn['ipn_id']}")
                return

        try:
            result = gateway.register_ipn(url, options["type"])
        except PesapalError as exc:
            raise CommandError(str(exc))

        self.stdout.write(
            self.style.SUCCESS(f"Registered {url} ({gateway.environment}, {options['type']})")
        )
        self.stdout.write("Add this to .env and restart gunicorn + celery:")
        self.stdout.write(f"PESAPAL_IPN_ID={result['ipn_id']}")
