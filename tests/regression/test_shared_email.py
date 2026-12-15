"""
One email address may have accounts of different types, never two of the same type
(decided on 14 December 2026, accounts/shared_email.py).
"""

import threading
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.db import connections
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import Category, Role, Staff, UserProfile
from accounts.shared_email import account_type, email_is_taken
from kyc.models import KYCVerificationLevel
from onboarding.forms_social import SocialAuthCategoryForm
from onboarding.models import OnboardingProgress
from payments.models import Wallet

pytestmark = pytest.mark.django_db
PASSWORD = "Qa-Test-9931!"
EMAIL = "jane@example.com"


@pytest.fixture(autouse=True)
def clean(settings):
    cache.clear()
    for slug in ("investor", "business", "individual"):
        Category.objects.get_or_create(slug=slug, defaults={"name": slug.title()})


def member(username, kind, email=EMAIL, password=PASSWORD):
    user = User.objects.create_user(username, email, password)
    UserProfile.objects.update_or_create(
        user=user, defaults={"category": Category.objects.get(slug=kind)}
    )
    OnboardingProgress.objects.update_or_create(
        user=user,
        defaults={
            "email_verified": True,
            "category_selected": True,
            "profile_completed": True,
            "completed_at": timezone.now(),
        },
    )
    KYCVerificationLevel.objects.update_or_create(user=user, defaults={"identity_verified": True})
    Wallet.objects.update_or_create(user=user, defaults={"balance": Decimal("100")})
    return User.objects.get(pk=user.pk)


def as_user(user):
    client = Client()
    client.force_login(user, backend="accounts.backends.CaseInsensitiveAuthBackend")
    return client


def register(kind, email=EMAIL):
    data = {
        "first_name": "Jane",
        "last_name": "Doe",
        "email": email,
        "category": Category.objects.get(slug=kind).pk,
        "password": PASSWORD,
        "password_confirm": PASSWORD,
        "gdpr_consent": "on",
    }
    return Client().post(reverse("onboarding:register"), data)


def test_register_one_account_of_each_type():
    assert register("investor").status_code == 302
    assert register("business").status_code == 302
    response = register("investor", EMAIL.upper())
    assert "already has an account of this type" in response.content.decode()
    assert User.objects.filter(email__iexact=EMAIL).count() == 2


@pytest.mark.django_db(transaction=True)
def test_a_double_click_creates_one_account():
    start = threading.Barrier(3)

    def send():
        try:
            start.wait()
            register("investor")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=send) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert User.objects.filter(email=EMAIL).count() == 1


def test_a_staff_account_is_its_own_type():
    staff = member("sam", "investor")
    Staff.objects.create(user=staff, role=Role.objects.create(name="Helper"), employee_id="S1")
    staff = User.objects.get(pk=staff.pk)
    assert account_type(staff) == "staff"
    assert not email_is_taken(EMAIL, "investor")
    assert email_is_taken(EMAIL, "staff")


class TestLogin:
    def login(self, name, password=PASSWORD):
        client = Client()
        response = client.post(reverse("login"), {"username": name, "password": password})
        return client.session.get("_auth_user_id"), response

    def test_the_password_tells_which_account(self):
        investor = member("jane1", "investor", password="First-Pass-11!")
        business = member("jane2", "business", password="Second-Pass-22!")
        assert self.login(EMAIL, "First-Pass-11!")[0] == str(investor.pk)
        assert self.login(EMAIL, "Second-Pass-22!")[0] == str(business.pk)

    def test_same_password_asks_for_the_username(self):
        member("jane1", "investor")
        business = member("jane2", "business")
        logged_in, response = self.login(EMAIL)
        html = response.content.decode()
        assert logged_in is None and "jane1 (Investor)" in html and "jane2 (Business)" in html
        assert "jane1" not in self.login(EMAIL, "wrong")[1].content.decode()
        assert self.login("jane2")[0] == str(business.pk)


def test_password_reset_sends_one_email_per_account():
    member("jane1", "investor")
    member("jane2", "business")
    Client().post(reverse("password_reset"), {"email": EMAIL})
    bodies = [message.body for message in mail.outbox]
    assert len(bodies) == 2
    assert any("jane1" in body and "Investor" in body for body in bodies)
    assert any("jane2" in body and "Business" in body for body in bodies)


def test_change_to_an_address_of_another_type_only():
    from accounts.email_change import confirm, send_confirmation

    other = member("other", "investor", email="other@example.com")
    member("jane1", "investor")
    send_confirmation(other, EMAIL)
    token = mail.outbox[-1].body.split("/confirm-email/")[1].split("/")[0]
    assert confirm(other, token)[0] is False

    for name in ("shop", "shop2"):
        shop = member(name, "business", email=f"{name}@example.com")
        send_confirmation(shop, EMAIL)
        token = mail.outbox[-1].body.split("/confirm-email/")[1].split("/")[0]
        assert confirm(shop, token)[0] is (name == "shop")


def test_google_member_sees_only_free_types():
    member("jane1", "investor")
    google = member("jane.g", "individual")
    OnboardingProgress.objects.filter(user=google).update(category_selected=False)
    google = User.objects.get(pk=google.pk)
    assert account_type(google) is None  # "individual" was only a placeholder
    form = SocialAuthCategoryForm(user=google)
    slugs = set(form.fields["category"].queryset.values_list("slug", flat=True))
    assert "investor" not in slugs and {"business", "individual"} <= slugs

    url = reverse("onboarding:select_category_social")
    as_user(google).post(url, {"category": Category.objects.get(slug="investor").pk})
    assert UserProfile.objects.get(user=google).category.slug == "individual"


class TestTransfer:
    url = property(lambda self: reverse("payments:wallet_transfer"))

    def test_sender_chooses_the_account(self):
        sender = member("tom", "individual", email="tom@example.com")
        member("jane1", "investor")
        business = member("jane2", "business")
        client = as_user(sender)
        data = {"recipient_email": EMAIL, "amount": "10", "note": ""}

        html = client.post(self.url, data).content.decode()
        assert "more than one account" in html
        assert "Investor account" in html and "Business account" in html

        response = client.post(self.url, {**data, "recipient_type": "business"}, follow=True)
        assert "(Business account)" in response.content.decode()
        code = sender.transfer_otps.get(is_used=False).otp_code
        client.post(reverse("payments:wallet_transfer_verify"), {"otp_code": code})
        assert Wallet.objects.get(user=business).balance == 110
        assert Wallet.objects.get(user__username="jane1").balance == 100

    def test_not_to_the_same_account(self):
        sender = member("jane1", "investor")
        data = {"recipient_email": EMAIL, "amount": "10", "note": ""}
        html = as_user(sender).post(self.url, data).content.decode()
        assert "You cannot transfer money to yourself" in html


def test_admin_keeps_the_rule(admin_client):
    member("jane1", "investor")
    other = member("other", "investor", email="other@example.com")
    url = reverse("admin:auth_user_change", args=[other.pk])
    form = admin_client.get(url).context["adminform"].form
    data = {name: value for name, value in form.initial.items() if value not in (None, [])}
    joined = data.pop("date_joined")
    data.pop("last_login", None)
    data.update(
        {"date_joined_0": joined.date(), "date_joined_1": joined.time().replace(microsecond=0)}
    )
    admin_client.post(url, {**data, "email": EMAIL})
    other.refresh_from_db()
    assert other.email == "other@example.com"
    admin_client.post(url, {**data, "email": "new@example.com"})
    other.refresh_from_db()
    assert other.email == "new@example.com"


@pytest.mark.parametrize("path, target", [("signup", "onboarding:register"), ("login", "login")])
def test_builtin_pages_lead_to_our_own(path, target):
    assert Client().get(f"/accounts/{path}/").url == reverse(target)
