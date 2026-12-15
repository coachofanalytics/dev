import os
import sys

import django

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from django.conf import settings  # noqa: E402

if not settings.configured:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "biashara_bridges.settings")
    django.setup()

from kyc.models import KYCEscalation  # noqa: E402


def verify():
    print("\n--- Verifying KYC Escalations ---")
    escalations = KYCEscalation.objects.all().order_by("-created_at")

    count = escalations.count()
    print(f"Total Escalations Found: {count}")

    if count > 0:
        print("\nLatest Escalation Details:")
        esc = escalations.first()
        print(f"ID:       {esc.id}")
        print(f"User:     {esc.user.username}")
        print(f"Reason:   {esc.get_reason_display()}")
        print(f"Priority: {esc.get_priority_display()}")
        print(f"Status:   {esc.get_status_display()}")
        print("-" * 30)
        print(f"Description:\n{esc.description}")
        print("-" * 30)
        print("This record is visible to staff in the Django Admin panel under KYC > Escalations.")
    else:
        print(
            "No escalations found. The risk score might not have been high enough or logic failed."
        )


# Run verification
verify()
