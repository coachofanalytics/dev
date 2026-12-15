import os
import sys

import django
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

if not settings.configured:
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "biashara_bridges.settings")
    try:
        django.setup()
    except Exception as e:
        print(f"Setup warning: {e}")

from kyc.models import KYCEscalation, KYCRiskScore

User = get_user_model()


def verify():
    print("\n>>> VERIFYING STAFF DASHBOARD")

    # Clean up old test data if any
    User.objects.filter(username="staff_script_test").delete()
    User.objects.filter(username="user_script_test").delete()

    # Reuse Staff
    staff = User.objects.filter(is_staff=True).first()
    if not staff:
        staff = User.objects.create_user(
            username="staff_script_test", password="password", is_staff=True
        )
    print(f"Using staff: {staff.username}")

    # Reuse User
    print("Fetching existing user...")
    user = User.objects.first()
    if not user:
        print("No users found! creating one...")
        user = User.objects.create_user(username="script_fallback", password="password")

    # Check if risk score exists
    if hasattr(user, "kyc_risk_score"):
        score = user.kyc_risk_score
        print("Using existing risk score.")
    else:
        print("Creating risk score...")
        score = KYCRiskScore.objects.create(
            user=user, total_score=45, risk_level="high", review_notes=""
        )
    print("Created risk score. Creating escalation...")
    escalation = KYCEscalation.objects.create(
        user=user,
        risk_score=score,
        reason="high_risk_score",
        description="Automated high risk score flag",
        status="open",
        priority="high",
        resolution_notes="",
    )
    print("Created escalation.")

    # Verify Views
    client = Client()
    client.force_login(staff)

    # 1. List View
    url_list = "/kyc/staff/escalations/"  # Hardcoded to check URL config too, or use reverse
    try:
        url_list = reverse("kyc:staff_escalation_list")
    except Exception:
        print("❌ Could not reverse 'kyc:staff_escalation_list'")

    resp = client.get(url_list)
    if resp.status_code == 200:
        print("✅ Staff Escalation List loaded (200 OK)")
        if "user_script_test" in str(resp.content):
            print("✅ Content verified (found user).")
        else:
            print("⚠️ User not found in content (maybe pagination?)")
    else:
        print(f"❌ List view failed: {resp.status_code}")

    # 2. Detail/Resolve View
    url_detail = reverse("kyc:staff_resolve_escalation", args=[escalation.id])
    resp = client.get(url_detail)
    if resp.status_code == 200:
        print("✅ Resolve View loaded (200 OK)")
    else:
        print(f"❌ Resolve view failed: {resp.status_code}")

    # 3. Resolve Action
    resp = client.post(
        url_detail, {"action": "resolve", "resolution_notes": "Verifier script resolved this."}
    )

    if resp.status_code == 302:
        print("✅ Resolve POST redirected (Success).")
        escalation.refresh_from_db()
        if escalation.status == "resolved":
            print("✅ Escalation status updated to 'resolved'.")
        else:
            print(f"❌ Escalation status mismatch: {escalation.status}")
    else:
        print(f"❌ Resolve POST failed: {resp.status_code}")

    # Cleanup
    # user.delete() # Cascade deletes escalation
    # staff.delete()


verify()
