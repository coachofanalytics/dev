"""
Pytest configuration and fixtures for Biashara Bridges testing.

This module provides shared fixtures and configuration for all tests.
"""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from faker import Faker

from accounts.models import Category
from marketplace.models import BusinessProfile
from payments.models import Wallet

# Initialize Faker
fake = Faker()


# Override static files storage for tests to avoid manifest issues
@pytest.fixture(autouse=True)
def override_staticfiles_storage(settings):
    """Use simple static files storage in tests to avoid manifest issues."""
    settings.STATICFILES_STORAGE = "django.contrib.staticfiles.storage.StaticFilesStorage"


@pytest.fixture(autouse=True)
def disable_captcha_in_tests(settings):
    """Bypass the registration captcha so tests don't need to seed sessions."""
    settings.DISABLE_CAPTCHA = True


# No django_db_setup override here on purpose: pytest-django then creates a throwaway `test_<name>` database,
# runs the migrations into it and drops it after the run. An empty override (as before 2026-11-17) made pytest
# use the configured database itself, and the TransactionTestCase suites truncated every table in it.


@pytest.fixture
def api_client():
    """Provide a Django test client."""
    return Client()


@pytest.fixture
def create_user(db):
    """Factory fixture for creating test users."""

    def make_user(
        username: str = None, email: str = None, password: str = "testpass123", **kwargs
    ) -> User:
        """
        Create and return a test user.

        Args:
            username: Username (auto-generated if not provided)
            email: Email (auto-generated if not provided)
            password: Password (default: testpass123)
            **kwargs: Additional fields for User model

        Returns:
            User: Created user instance
        """
        if not username:
            username = fake.user_name()
        if not email:
            email = fake.email()

        user = User.objects.create_user(username=username, email=email, password=password, **kwargs)
        return user

    return make_user


@pytest.fixture
def authenticated_user(db, api_client, create_user):
    """
    Provide an authenticated user and client.

    Returns:
        tuple: (user, client) where client is logged in as user
    """
    user = create_user()
    api_client.force_login(user)
    return user, api_client


@pytest.fixture
def investor_user(db, create_user):
    """Create a user with Investor category."""
    category, _ = Category.objects.get_or_create(
        name="Investor", defaults={"slug": "investor", "is_active": True}
    )
    user = create_user()
    user.profile.category = category
    user.profile.save()
    return user


@pytest.fixture
def business_user(db, create_user):
    """Create a user with Business category."""
    category, _ = Category.objects.get_or_create(
        name="Business", defaults={"slug": "business", "is_active": True}
    )
    user = create_user()
    user.profile.category = category
    user.profile.save()
    return user


@pytest.fixture
def individual_user(db, create_user):
    """Create a user with Individual category."""
    category, _ = Category.objects.get_or_create(
        name="Individual", defaults={"slug": "individual", "is_active": True}
    )
    user = create_user()
    user.profile.category = category
    user.profile.save()
    return user


@pytest.fixture
def user_with_wallet(db, create_user):
    """Create a user with a wallet."""
    user = create_user()
    # Wallet should be auto-created by signal, but ensure it exists
    if not hasattr(user, "wallet"):
        Wallet.objects.create(user=user)
    return user


@pytest.fixture
def business_profile(db, business_user):
    """Create a business profile for testing."""
    profile, _ = BusinessProfile.objects.get_or_create(
        user=business_user,
        defaults={
            "company_name": fake.company(),
            "industry": "Technology",
            "company_size": "10-50",
            "description": fake.text(),
            "funding_amount_seeking": 100000.00,
            "equity_offered": 10.0,
            "funding_stage": "seed",
        },
    )
    return profile


@pytest.fixture
def sample_categories(db):
    """Create sample user categories."""
    categories = []
    for name in ["Investor", "Business", "Individual"]:
        category, _ = Category.objects.get_or_create(
            name=name, defaults={"slug": name.lower(), "is_active": True}
        )
        categories.append(category)
    return categories


# Marker for database access
pytestmark = pytest.mark.django_db
