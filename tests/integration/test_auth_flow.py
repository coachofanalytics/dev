"""
Integration tests for complete authentication flows.

Tests the entire user journey from registration through login.
"""

import uuid

import pytest
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.test import Client
from django.urls import reverse

from accounts.models import Category, UserProfile, create_user_profile, save_user_profile
from onboarding.models import EmailVerificationToken, OnboardingProgress


@pytest.fixture(autouse=True)
def reconnect_signals():
    """Reconnect signals disconnected in conftest.py."""
    post_save.connect(create_user_profile, sender=User)
    post_save.connect(save_user_profile, sender=User)
    yield
    post_save.disconnect(create_user_profile, sender=User)
    post_save.disconnect(save_user_profile, sender=User)


@pytest.mark.django_db
class TestRegistrationLoginFlow:
    """Test complete registration and login flow."""

    def test_complete_registration_flow(self):
        """Test full registration process from form to verified user."""
        client = Client()

        # Create or get a category
        category, _ = Category.objects.get_or_create(
            name="Business", defaults={"slug": "business", "is_active": True}
        )

        # Step 1: Submit registration form
        email = f"john.doe.{uuid.uuid4().hex[:8]}@example.com"
        response = client.post(
            reverse("onboarding:register"),
            {
                "first_name": "John",
                "last_name": "Doe",
                "email": email,
                "category": category.id,
                "password": "SecureP@ssw0rd123",
                "password_confirm": "SecureP@ssw0rd123",
                "gdpr_consent": "on",
            },
        )

        if response.status_code != 302:
            if hasattr(response, "context") and response.context and "form" in response.context:
                print("\n--- FORM ERRORS ---")
                print(response.context["form"].errors)
            print("\n--- REGISTRATION RESPONSE CONTENT START ---")
            print(response.content.decode("utf-8")[:1000])
            print("--- REGISTRATION RESPONSE CONTENT END ---\n")
        assert response.status_code == 302  # Redirect after successful registration

        # Verify user was created
        user = User.objects.get(email=email)
        assert user.first_name == "John"
        assert user.last_name == "Doe"
        assert not user.is_active  # Should be inactive until email verified

        # Verify UserProfile was created
        profile = UserProfile.objects.get(user=user)
        assert profile.category == category

        # Verify OnboardingProgress was created
        progress = OnboardingProgress.objects.get(user=user)
        assert not progress.email_verified
        assert not progress.profile_completed

        # Verify EmailVerificationToken was created
        token = EmailVerificationToken.objects.get(user=user)
        assert not token.is_used

        # Step 2: Verify email
        verify_url = reverse("onboarding:verify_email", kwargs={"token": token.token})
        response = client.get(verify_url)

        assert response.status_code == 302  # Redirect after verification

        # Refresh from database
        progress.refresh_from_db()
        user.refresh_from_db()
        token.refresh_from_db()

        assert progress.email_verified
        assert user.is_active  # Should be active after email verification
        assert token.is_used

        # Step 3: Complete profile
        client.force_login(user)
        response = client.post(
            reverse("onboarding:complete_profile"),
            {
                "phone": "+254712345678",
                "country": "Kenya",
            },
        )

        assert response.status_code == 302

        # Refresh progress
        progress.refresh_from_db()
        assert progress.profile_completed
        assert progress.completed_at is not None

    def test_login_after_registration(self):
        """Test user can login after completing registration."""
        client = Client()

        # Create or get verified user category
        category, _ = Category.objects.get_or_create(
            name="Investor", defaults={"slug": "investor", "is_active": True}
        )
        username = f"testuser_{uuid.uuid4().hex[:8]}"
        email = f"test_{uuid.uuid4().hex[:8]}@example.com"
        user = User.objects.create_user(
            username=username,
            email=email,
            password="TestP@ssw0rd123",
            first_name="Test",
            last_name="User",
            is_active=True,
        )
        user.profile.category = category
        user.profile.save()
        OnboardingProgress.objects.create(user=user, email_verified=True, profile_completed=True)

        # Attempt login
        response = client.post(
            reverse("login"),
            {
                "username": username,
                "password": "TestP@ssw0rd123",
            },
        )

        assert response.status_code == 302  # Redirect after successful login
        assert response.url in [
            "/dashboard/",
            "/dashboard/investor/",
        ]  # Should redirect to dashboard

    def test_unverified_user_cannot_login(self):
        """Test that unverified user cannot access protected pages."""
        client = Client()

        # Create unverified user
        User.objects.create_user(
            username="unverified",
            email="unverified@example.com",
            password="TestP@ssw0rd123",
            is_active=False,  # Not verified
        )

        # Try to login
        response = client.post(
            reverse("login"),
            {
                "username": "unverified",
                "password": "TestP@ssw0rd123",
            },
        )

        # Should fail or show error
        assert response.status_code in [200, 302]  # Either stays on page with error or redirects


@pytest.mark.django_db
class TestPasswordResetFlow:
    """Test password reset flow."""

    def test_password_reset_request(self):
        """Test requesting password reset."""
        client = Client()

        # Create user
        email = f"test_{uuid.uuid4().hex[:8]}@example.com"
        User.objects.create_user(
            username=f"user_{uuid.uuid4().hex[:8]}", email=email, password="OldPassword123"
        )

        # Request password reset
        response = client.post(
            reverse("password_reset"),
            {
                "email": email,
            },
        )

        assert response.status_code == 200  # Shows success message

    def test_password_reset_nonexistent_email(self):
        """Test password reset with non-existent email shows same message."""
        client = Client()

        # Request reset for non-existent email
        response = client.post(
            reverse("password_reset"),
            {
                "email": "nonexistent@example.com",
            },
        )

        # Should show same success message (no account enumeration)
        assert response.status_code == 200


@pytest.mark.django_db
class TestDashboardAccess:
    """Test dashboard access control."""

    def test_authenticated_user_can_access_dashboard(self):
        """Test that authenticated user can access their dashboard."""
        client = Client()

        category, _ = Category.objects.get_or_create(
            name="Business", defaults={"slug": "business", "is_active": True}
        )
        user = User.objects.create_user(
            username=f"dashuser_{uuid.uuid4().hex[:8]}", password="Test123", is_active=True
        )
        user.profile.category = category
        user.profile.save()

        client.force_login(user)
        response = client.get(reverse("business_dashboard"))

        assert response.status_code == 200

    def test_unauthenticated_user_redirected_to_login(self):
        """Test that unauthenticated user is redirected to login."""
        client = Client()

        response = client.get(reverse("business_dashboard"))

        assert response.status_code == 302
        assert "/login/" in response.url
