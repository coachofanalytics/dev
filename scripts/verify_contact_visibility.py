import os
import sys
from unittest.mock import patch

import django
from django.conf import settings
from django.test import Client
from django.urls import reverse

# Setup Django environment
sys.path.append(os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

# Allow testserver in ALLOWED_HOSTS for the script
if "testserver" not in settings.ALLOWED_HOSTS:
    if isinstance(settings.ALLOWED_HOSTS, list):
        settings.ALLOWED_HOSTS.append("testserver")
    else:
        # If it's a tuple or other, we might need a different approach but usually it's a list from decouple
        settings.ALLOWED_HOSTS = list(settings.ALLOWED_HOSTS) + ["testserver"]

from django.contrib.auth import get_user_model  # noqa: E402

from accounts.models import Category  # noqa: E402
from marketplace.models import BusinessProfile  # noqa: E402

User = get_user_model()


def verify_contact_visibility():
    print(">>> STARTING CONTACT VISIBILITY VERIFICATION")

    # Mock AuditService to avoid DB constraint issues in scripts
    with (
        patch("audit.services.audit_service.AuditService.log_event"),
        patch("audit.services.audit_service.AuditService.log_login_attempt"),
        patch("audit.services.audit_service.AuditService.log_user_action"),
    ):

        # 1. Setup Categories
        investor_cat, _ = Category.objects.get_or_create(name="Investor", slug="investor")
        business_cat, _ = Category.objects.get_or_create(name="Business", slug="business")
        individual_cat, _ = Category.objects.get_or_create(name="Individual", slug="individual")

        # 2. Setup Users
        investor_user, _ = User.objects.get_or_create(
            username="test_investor", defaults={"email": "investor@test.com"}
        )
        investor_user.profile.category = investor_cat
        investor_user.profile.save()

        business_user, _ = User.objects.get_or_create(
            username="test_business", defaults={"email": "business@test.com"}
        )
        business_user.profile.category = business_cat
        business_user.profile.save()

        # Create Business Profile
        business_profile, _ = BusinessProfile.objects.get_or_create(
            user=business_user, defaults={"company_name": "Test Corp", "industry": "Technology"}
        )

        client = Client()

        # 3. Test Investor viewing Business Detail
        investor_user.refresh_from_db()
        print(f">>> Investor username: {investor_user.username}")
        print(f">>> Investor category: {investor_user.profile.category}")
        print(f">>> Investor category slug: {investor_user.profile.category.slug}")

        print("Testing Investor viewing Business Detail...")
        client.force_login(investor_user)
        response = client.get(reverse("marketplace:business_detail", args=[business_user.id]))

        # Check for "Platform Communication Only" notice
        content_decoded = response.content.decode("utf-8")
        if "Platform Communication Only" not in content_decoded:
            print("!!! Notice NOT found in response content.")
            # Save response to a file for manual inspection if needed
            with open("debug_response.html", "w", encoding="utf-8") as f:
                f.write(content_decoded)

        assert (
            "Platform Communication Only" in content_decoded
        ), "Investor should see platform notice"
        # Check that "Send Email" is NOT present
        assert b"Send Email" not in response.content, "Investor should NOT see Send Email button"

        # 4. Test Investor viewing Business Profile Page
        print("Testing Investor viewing Business User Profile...")
        response = client.get(reverse("profile", args=[business_user.username]))
        assert (
            b"Contact Details Hidden" in response.content
        ), "Investor should see Details Hidden on profile"

        # 5. Test Business viewing another Business (should see contacts)
        print("Testing Business viewing another Business...")
        other_business_user, _ = User.objects.get_or_create(
            username="other_business", defaults={"email": "other@test.com"}
        )
        other_business_user.profile.category = business_cat
        other_business_user.profile.save()

        client.force_login(other_business_user)
        response = client.get(reverse("marketplace:business_detail", args=[business_user.id]))

        assert (
            b"Platform Communication Only" not in response.content
        ), "Business should NOT see platform lock"
        assert b"Send Email" in response.content, "Business should see Send Email button"

        print("\n>>> CONTACT VISIBILITY VERIFICATION SUCCESSFUL")


if __name__ == "__main__":
    verify_contact_visibility()
