"""
Tests for onboarding app - registration and email verification.
"""

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Category, UserProfile
from onboarding.models import EmailVerificationToken, OnboardingProgress
from onboarding.services.onboarding_service import OnboardingService


class RegistrationTestCase(TestCase):
    """Tests for user registration functionality."""

    def setUp(self):
        """Set up test client and categories.

        Categories are seeded by accounts/migrations/0004_seed_categories.py,
        so use get_or_create to be idempotent.
        """
        self.client = Client()
        self.individual, _ = Category.objects.get_or_create(
            slug="individual",
            defaults={"name": "Individual", "is_active": True},
        )
        self.business, _ = Category.objects.get_or_create(
            slug="business",
            defaults={"name": "Business", "is_active": True},
        )
        self.investor, _ = Category.objects.get_or_create(
            slug="investor",
            defaults={"name": "Investor", "is_active": True},
        )

    def test_registration_page_loads(self):
        """Test that registration page loads successfully."""
        response = self.client.get(reverse("onboarding:register"))
        self.assertEqual(response.status_code, 200)

    def test_registration_page_shows_active_categories(self):
        """Test that registration form shows only active categories."""
        response = self.client.get(reverse("onboarding:register"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Individual")
        self.assertContains(response, "Business")
        self.assertContains(response, "Investor")

    def test_registration_with_valid_data(self):
        """Test registration with valid data creates user."""
        self.client.post(
            reverse("onboarding:register"),
            {
                "first_name": "John",
                "last_name": "Doe",
                "email": "john.doe@example.com",
                "category": self.individual.id,
                "password": "securepass123",
                "password_confirm": "securepass123",
                "gdpr_consent": "on",
            },
        )
        user_exists = User.objects.filter(email="john.doe@example.com").exists()
        self.assertTrue(user_exists)

    def test_registration_with_existing_email(self):
        """Test registration with existing email shows error."""
        user = User.objects.create_user(
            username="existing", email="existing@example.com", password="testpass123"
        )
        UserProfile.objects.update_or_create(user=user, defaults={"category": self.individual})
        response = self.client.post(
            reverse("onboarding:register"),
            {
                "first_name": "John",
                "last_name": "Doe",
                "email": "existing@example.com",
                "category": self.individual.id,
                "password": "securepass123",
                "password_confirm": "securepass123",
                "gdpr_consent": "on",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already has an account of this type")

    def test_registration_with_mismatched_passwords(self):
        """Test registration with mismatched passwords shows error."""
        response = self.client.post(
            reverse("onboarding:register"),
            {
                "first_name": "John",
                "last_name": "Doe",
                "email": "john.doe@example.com",
                "category": self.individual.id,
                "password": "securepass123",
                "password_confirm": "differentpass123",
                "gdpr_consent": "on",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "do not match")

    def test_registration_creates_inactive_user(self):
        """Test that registered user is inactive until email verified."""
        self.client.post(
            reverse("onboarding:register"),
            {
                "first_name": "John",
                "last_name": "Doe",
                "email": "john.doe@example.com",
                "category": self.individual.id,
                "password": "securepass123",
                "password_confirm": "securepass123",
                "gdpr_consent": "on",
            },
        )
        user = User.objects.get(email="john.doe@example.com")
        self.assertFalse(user.is_active)


class EmailVerificationTestCase(TestCase):
    """Tests for email verification functionality."""

    def setUp(self):
        """Set up test client, user and verification token."""
        self.client = Client()
        self.category, _ = Category.objects.get_or_create(
            slug="individual",
            defaults={"name": "Individual", "is_active": True},
        )
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123", is_active=False
        )
        self.user.profile.category = self.category
        self.user.profile.save()
        self.progress = OnboardingProgress.objects.create(
            user=self.user, email_verified=False, profile_completed=False
        )
        self.token = EmailVerificationToken.objects.create(user=self.user)

    def test_check_email_page_loads(self):
        """Test that check email page loads successfully."""
        response = self.client.get(reverse("onboarding:check_email"))
        self.assertEqual(response.status_code, 200)

    def test_verify_email_with_valid_token(self):
        """Test email verification with valid token activates user."""
        self.client.get(reverse("onboarding:verify_email", args=[self.token.token]))
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_verify_email_with_invalid_token(self):
        """Test email verification with invalid token redirects."""
        response = self.client.get(reverse("onboarding:verify_email", args=["invalid-token-12345"]))
        self.assertIn(response.status_code, [200, 302])

    def test_verification_token_marked_as_used(self):
        """Test that verification token is marked as used after verification."""
        self.client.get(reverse("onboarding:verify_email", args=[self.token.token]))
        self.token.refresh_from_db()
        self.assertTrue(self.token.is_used)


class OnboardingServiceTestCase(TestCase):
    """Tests for OnboardingService functionality."""

    def setUp(self):
        """Set up test data."""
        self.category, _ = Category.objects.get_or_create(
            slug="individual",
            defaults={"name": "Individual", "is_active": True},
        )
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123", is_active=False
        )

    def test_create_onboarding_progress(self):
        """Test creating onboarding progress."""
        progress = OnboardingService.create_onboarding_progress(self.user)
        self.assertIsNotNone(progress)
        self.assertEqual(progress.user, self.user)

    def test_generate_verification_token(self):
        """Test generating verification token."""
        token = OnboardingService.generate_verification_token(self.user)
        self.assertIsNotNone(token)
        self.assertEqual(token.user, self.user)
        self.assertFalse(token.is_used)

    def test_verify_email_token_success(self):
        """Test successful email token verification."""
        OnboardingProgress.objects.create(user=self.user)
        token = EmailVerificationToken.objects.create(user=self.user)
        success, user, message = OnboardingService.verify_email_token(token.token)
        self.assertTrue(success)
        self.assertEqual(user, self.user)

    def test_verify_email_token_invalid(self):
        """Test invalid email token verification."""
        success, user, message = OnboardingService.verify_email_token("invalid-token")
        self.assertFalse(success)
        self.assertIsNone(user)
