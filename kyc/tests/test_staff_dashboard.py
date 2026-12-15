from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from kyc.models import KYCEscalation, KYCRiskScore

User = get_user_model()


class StaffDashboardTest(TestCase):
    def setUp(self):
        # Create staff user
        self.staff_user = User.objects.create_user(
            username="staff_test", password="password", is_staff=True
        )
        self.client = Client()
        self.client.force_login(self.staff_user)

        # Create user + escalation
        self.user = User.objects.create_user(username="risky_user", password="password")
        self.score = KYCRiskScore.objects.create(user=self.user, total_score=40, risk_level="high")
        self.escalation = KYCEscalation.objects.create(
            user=self.user, risk_score=self.score, reason="high_risk_score", status="open"
        )

    def test_escalation_list(self):
        print("\n>>> TESTING STAFF ESCALATION LIST")
        url = reverse("kyc:staff_escalation_list")
        response = self.client.get(url)
        print(f"URL: {url}, Status: {response.status_code}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "High Risk Score")
        self.assertContains(response, "risky_user")
        print("✅ List view loaded successfully with escalation data.")

    def test_escalation_detail(self):
        print("\n>>> TESTING STAFF ESCALATION RESOLVE")
        url = reverse("kyc:staff_resolve_escalation", args=[self.escalation.id])
        response = self.client.get(url)
        print(f"URL: {url}, Status: {response.status_code}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Resolution")
        print("✅ Resolve view loaded successfully.")

        # Test Resolve Action
        response = self.client.post(
            url, {"action": "resolve", "resolution_notes": "Fixed via test"}
        )
        print(f"Post Resolve Status: {response.status_code}")
        self.assertRedirects(response, reverse("kyc:staff_escalation_list"))

        self.escalation.refresh_from_db()
        self.assertEqual(self.escalation.status, "resolved")
        print("✅ Escalation resolved successfully.")
