"""
Pesapal payment check: confirms this environment can take Pesapal payments.

    python manage.py pesapal_check
    python manage.py pesapal_check --status <OrderTrackingId>

Checks the settings, that the legacy gateways are off, that we can get an
access token, that PESAPAL_IPN_ID is registered for this site's IPN URL, and
(optionally) looks up one order's verified status. Makes no payments and
changes nothing.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from payments.legacy_gateways import enabled_gateways
from payments.services.pesapal_service import PesapalError, PesapalGateway


class Command(BaseCommand):
    help = "Check the Pesapal configuration and connectivity (read-only)"

    def add_arguments(self, parser):
        parser.add_argument("--status", metavar="ORDER_TRACKING_ID", help="Look up one order")

    def handle(self, *args, **options):
        problems = []
        ok = self.style.SUCCESS("OK  ")
        bad = self.style.ERROR("FAIL")

        def report(passed, label, detail=""):
            self.stdout.write(f"{ok if passed else bad} {label}{(': ' + detail) if detail else ''}")
            if not passed:
                problems.append(label)

        env = settings.PESAPAL_ENVIRONMENT
        report(settings.ENABLE_PESAPAL, "ENABLE_PESAPAL is on")
        report(env in ("sandbox", "live"), "PESAPAL_ENVIRONMENT", env)
        report(
            bool(settings.PESAPAL_CONSUMER_KEY and settings.PESAPAL_CONSUMER_SECRET),
            "Consumer key/secret set",
        )
        report(
            settings.PESAPAL_CURRENCY == settings.PAYMENT_CURRENCY,
            "PESAPAL_CURRENCY matches wallet currency",
            f"{settings.PESAPAL_CURRENCY} vs {settings.PAYMENT_CURRENCY}",
        )
        legacy = [g for g in enabled_gateways() if g != "pesapal"]
        report(not legacy, "Legacy gateways are off", ", ".join(legacy) or "none enabled")
        ipn_url = settings.SITE_URL.rstrip("/") + reverse("payments:pesapal_ipn")
        report(ipn_url.startswith("https://"), "IPN URL is public https", ipn_url)
        self.stdout.write(
            "INFO IPN IP allowlist: "
            + (
                ", ".join(settings.PESAPAL_IPN_ALLOWED_IPS)
                or "not set (every IPN is still verified with Pesapal before use)"
            )
        )

        gateway = PesapalGateway.from_settings()
        if gateway.validate_config():
            try:
                gateway._get_token()
                report(True, f"Authenticated with Pesapal ({env})")
            except PesapalError as exc:
                report(False, f"Authenticate with Pesapal ({env})", str(exc))
            else:
                try:
                    ipns = gateway.list_ipns()
                    match = [i for i in ipns if i.get("ipn_id") == settings.PESAPAL_IPN_ID]
                    if not settings.PESAPAL_IPN_ID:
                        report(False, "PESAPAL_IPN_ID set", "run manage.py pesapal_register_ipn")
                    elif not match:
                        report(False, "PESAPAL_IPN_ID is registered with Pesapal")
                    else:
                        registered = match[0].get("url")
                        report(
                            registered == ipn_url,
                            "PESAPAL_IPN_ID points at this site",
                            registered or "",
                        )
                except PesapalError as exc:
                    report(False, "List registered IPNs", str(exc))

                if options["status"]:
                    try:
                        s = gateway.get_transaction_status(options["status"])
                        report(
                            True,
                            "Order status",
                            f"{s['status']} ({s['description']}) {s['currency']} {s['amount']} "
                            f"ref={s['merchant_reference']} code={s['confirmation_code']}",
                        )
                    except PesapalError as exc:
                        report(False, "Order status", str(exc))

        if problems:
            raise CommandError(f"{len(problems)} check(s) failed: {', '.join(problems)}")
        self.stdout.write(self.style.SUCCESS("Pesapal payment check passed."))
