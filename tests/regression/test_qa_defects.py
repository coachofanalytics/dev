"""
The defects found in the QA round of 14 December 2026 (tracker BB-QA-002). Each test names the
defect it guards, so a failure here means an old problem is back.
"""

import io
import json
import re
import threading
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pyotp
import pytest
from django.conf import settings as site_settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connections, transaction
from django.template import TemplateSyntaxError
from django.template.loader import get_template
from django.template.utils import get_app_template_dirs
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.mfa.models import MFADevice
from accounts.models import Category, UserProfile
from audit.models import AuditLog
from kyc.models import KYCDocument, KYCEscalation, KYCVerificationLevel
from marketplace.models import (
    BusinessProfile,
    Investment,
    InvestmentOpportunity,
    JobApplication,
    JobOpportunity,
    SavedItem,
)
from onboarding.models import OnboardingProgress
from payments.models import (
    PaymentDispute,
    SubscriptionPlan,
    Transaction,
    UserSubscription,
    Wallet,
    WalletTransferOTP,
)
from payments.services.wallet_service import WalletService

pytestmark = pytest.mark.django_db
PASSWORD = "Qa-Test-9931!"


@pytest.fixture(autouse=True)
def isolated(settings, tmp_path):
    cache.clear()
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_ACCEL_REDIRECT = False
    settings.CELERY_TASK_ALWAYS_EAGER = True
    with (
        mock.patch("core.tasks.send_member_email.apply_async") as member_mail,
        mock.patch("core.notify.transaction.on_commit", side_effect=lambda queue: queue()),
    ):
        yield member_mail


def member(name, category, verified=True, balance="0", onboarded=True):
    user = User.objects.create_user(name, f"{name}@example.com", PASSWORD, first_name=name.title())
    slug = Category.objects.get_or_create(slug=category, defaults={"name": category.title()})[0]
    UserProfile.objects.update_or_create(
        user=user, defaults={"category": slug, "phone": "+254711111111", "address": "1 Secret Road"}
    )
    OnboardingProgress.objects.update_or_create(
        user=user,
        defaults={
            "email_verified": True,
            "category_selected": True,
            "profile_completed": onboarded,
            "completed_at": timezone.now() if onboarded else None,
        },
    )
    Wallet.objects.update_or_create(user=user, defaults={"balance": Decimal(balance)})
    if verified:
        KYCVerificationLevel.objects.update_or_create(
            user=user, defaults={"identity_verified": True}
        )
    return User.objects.get(pk=user.pk)  # without the cached, outdated profile


@pytest.fixture
def investor():
    return member("ivy", "investor", balance="100")


@pytest.fixture
def business():
    user = member("bob", "business")
    BusinessProfile.objects.update_or_create(
        user=user, defaults={"company_name": "Bob Ltd", "industry": "Technology"}
    )
    return user


@pytest.fixture
def individual():
    return member("ann", "individual", balance="100")


@pytest.fixture
def staff():
    return User.objects.create_user("sam", "sam@example.com", PASSWORD, is_staff=True)


@pytest.fixture
def offer(business):
    return InvestmentOpportunity.objects.create(
        business=business,
        title="Solar Round",
        description="d",
        amount_seeking=20000,
        minimum_investment=500,
        equity_percentage=12,
        industry="Energy",
        deadline=timezone.localdate() + timedelta(days=30),
    )


@pytest.fixture
def job(business):
    return JobOpportunity.objects.create(
        business=business,
        title="Driver",
        description="d",
        requirements="r",
        responsibilities="r",
        location="Nairobi",
        deadline=timezone.localdate() + timedelta(days=30),
    )


def as_user(user):
    client = Client()
    client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
    return client


def texts(response):
    return " ".join(str(message) for message in response.context["messages"])


def pdf(name="file.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4 test", content_type="application/pdf")


# ------------------------------------------------------------------ private files (DEF-001)


class TestPrivateFiles:
    def test_kyc_document_is_for_the_owner_and_staff_only(self, investor, business, staff):
        document = KYCDocument.objects.create(
            user=investor, document_type="national_id", document_file=pdf("id.pdf")
        )
        url = document.document_file.url
        assert "/login/" in Client().get(url).url
        assert as_user(business).get(url).status_code == 404
        assert as_user(investor).get(url).status_code == 200
        assert b"".join(as_user(staff).get(url).streaming_content) == b"%PDF-1.4 test"

    def test_cv_and_business_files(self, investor, business, individual, job):
        application = JobApplication.objects.create(
            job=job, applicant=individual, cover_letter="c", resume=pdf("cv.pdf")
        )
        url = application.resume.url
        assert as_user(business).get(url).status_code == 200
        assert as_user(individual).get(url).status_code == 200
        assert as_user(investor).get(url).status_code == 404

        profile = business.business_profile
        profile.business_plan = pdf("plan.pdf")
        profile.save()
        assert as_user(investor).get(profile.business_plan.url).status_code == 200
        assert as_user(individual).get(profile.business_plan.url).status_code == 404

    def test_nginx_sends_the_file_in_production(self, investor, settings):
        settings.MEDIA_ACCEL_REDIRECT = True
        document = KYCDocument.objects.create(
            user=investor, document_type="national_id", document_file=pdf("my id.pdf")
        )
        response = as_user(investor).get(document.document_file.url)
        assert response["X-Accel-Redirect"] == "/protected-media/" + document.document_file.name
        assert response["X-Content-Type-Options"] == "nosniff"
        assert "no-store" in response["Cache-Control"]

    @pytest.mark.parametrize("path", ["kyc_documents/../secret", "other/file.pdf", "kyc_documents"])
    def test_odd_paths_are_refused(self, staff, path):
        assert as_user(staff).get("/media/" + path).status_code == 404


# ------------------------------------------------------------------ wallet (DEF-003, 006, 024, 022, 023)


@pytest.mark.django_db(transaction=True)
def test_simultaneous_transfers_cannot_create_money():
    sender, receiver = member("race_a", "individual", balance="100"), member("race_b", "individual")
    start, results = threading.Barrier(4), []

    def send():
        try:
            mine = Wallet.objects.get(user=sender)
            theirs = Wallet.objects.get(user=receiver)
            start.wait()
            WalletService.transfer_funds(mine, theirs, Decimal("100"))
            results.append("sent")
        except ValueError:
            results.append("refused")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=send) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["refused", "refused", "refused", "sent"]
    assert Wallet.objects.get(user=sender).balance == 0
    assert Wallet.objects.get(user=receiver).balance == 100


def test_wallet_cannot_go_below_zero(individual):
    with pytest.raises(IntegrityError), transaction.atomic():
        Wallet.objects.filter(user=individual).update(balance=-1)


class TestTransfer:
    url = property(lambda self: reverse("payments:wallet_transfer"))
    verify = property(lambda self: reverse("payments:wallet_transfer_verify"))

    def start(self, client, email, amount="10"):
        return client.post(self.url, {"recipient_email": email, "amount": amount, "note": ""})

    def test_transfer_with_the_emailed_code(self, individual, investor):
        client = as_user(individual)
        assert self.start(client, investor.email).url == self.verify
        code = WalletTransferOTP.objects.get(user=individual).otp_code
        assert code in mail.outbox[-1].body
        client.post(self.verify, {"otp_code": code})
        assert Wallet.objects.get(user=individual).balance == 90
        assert Wallet.objects.get(user=investor).balance == 110

    def test_code_is_cancelled_after_five_wrong_tries(self, individual, investor):
        client = as_user(individual)
        self.start(client, investor.email)
        code = WalletTransferOTP.objects.get(user=individual).otp_code
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(4):
            assert client.post(self.verify, {"otp_code": wrong}).status_code == 200
        assert client.post(self.verify, {"otp_code": wrong}).url == self.url
        assert not WalletService.verify_transfer_otp(
            individual, code, investor.email, Decimal("10")
        )
        assert Wallet.objects.get(user=individual).balance == 100

    def test_unverified_member_cannot_send_money(self, investor):
        unverified = member("uma", "individual", verified=False, balance="50")
        assert self.start(as_user(unverified), investor.email).url == reverse("kyc:upload")
        assert not WalletTransferOTP.objects.exists()

    def test_shared_email_is_refused_not_a_crash(self, individual, investor, business):
        User.objects.filter(pk=business.pk).update(email=investor.email)
        response = self.start(as_user(individual), investor.email)
        assert "more than one account" in response.content.decode()


class TestPlans:
    @pytest.fixture
    def plan(self):
        return SubscriptionPlan.objects.create(
            name="Basic", slug="basic", description="d", price=20, features=["reports"]
        )

    def test_plan_without_a_category_is_listed_with_real_details(self, individual, plan):
        html = as_user(individual).get(reverse("payments:subscription_plans")).content.decode()
        assert "Basic" in html and "30 days" in html and "Reports" in html

    def test_renewing_early_keeps_the_paid_days(self, individual, plan):
        subscription = UserSubscription.objects.create(user=individual, plan=plan)
        subscription.activate()
        end = timezone.now() + timedelta(days=20)
        UserSubscription.objects.filter(pk=subscription.pk).update(end_date=end)
        as_user(individual).post(
            reverse("payments:subscription_renew", args=[subscription.pk]),
            {"payment_method": "wallet"},
        )
        subscription.refresh_from_db()
        assert subscription.end_date == end + timedelta(days=30)

    def test_cancelled_plan_stays_until_the_paid_date(self, individual, plan):
        subscription = UserSubscription.objects.create(user=individual, plan=plan)
        subscription.activate()
        client = as_user(individual)
        page = reverse("payments:subscription_cancel", args=[subscription.pk])
        assert client.get(page).status_code == 200  # DEF-030
        client.post(page)
        subscription.refresh_from_db()
        assert subscription.is_valid() and subscription.cancelled_at and not subscription.auto_renew
        assert "Cancelled, active until" in (
            client.get(reverse("payments:my_subscriptions")).content.decode()
        )

    def test_wallet_total_spent_and_invoice_link(self, individual, plan):
        client = as_user(individual)
        client.post(
            reverse("payments:subscription_purchase", args=[plan.pk]), {"payment_method": "wallet"}
        )
        assert client.get(reverse("payments:wallet_dashboard")).context["total_spent"] == 20
        assert "/payments/invoices/" in (
            client.get(reverse("payments:my_subscriptions")).content.decode()
        )


# ------------------------------------------------------------------ transaction history (DEF-015)


class TestTransactionHistory:
    url = property(lambda self: reverse("payments:transaction_history"))

    @pytest.fixture
    def history(self, individual):
        wallet = individual.wallet
        common = {"user": individual, "wallet": wallet, "payment_gateway": "pesapal"}
        Transaction.objects.create(
            **common, transaction_type="deposit", amount=1000, status="completed"
        )
        Transaction.objects.create(
            **common, transaction_type="deposit", amount=7, status="cancelled"
        )
        Transaction.objects.create(
            **common,
            transaction_type="subscription_payment",
            amount=20,
            status="completed",
            metadata={"plan_name": "Basic"},
        )
        return as_user(individual)

    def test_type_sign_currency_and_totals(self, history):
        response = history.get(self.url)
        html = response.content.decode()
        assert "+1,000.00 USD" in html and "-20.00 USD" in html and "KES" not in html
        assert "Plan: Basic" in html
        assert response.context["total_deposits"] == 1000
        assert response.context["total_spent"] == 20
        assert response.context["total_count"] == 3

    @pytest.mark.parametrize(
        "query,amounts",
        [
            ({"status": "cancelled"}, [7]),
            ({"type": "subscription_payment"}, [20]),
            ({"amount_min": "15", "amount_max": "500"}, [20]),
            ({"search": "basic"}, [20]),
            ({"date_from": "2999-01-01"}, []),
            ({"date_from": "nonsense", "amount_min": "NaN", "search": "\x00"}, [20, 7, 1000]),
        ],
    )
    def test_filters(self, history, query, amounts):
        found = history.get(self.url, query).context["transactions"]
        assert [int(t.amount) for t in found] == amounts
        export = history.get(reverse("payments:export_transactions"), query).content.decode()
        assert export.strip().count("\n") == len(amounts)


# ------------------------------------------------------------------ accounts (DEF-005, 007, 008, 026, 027, 044)


class TestEmailChange:
    def edit(self, client, email):
        data = {"first_name": "A", "last_name": "B", "email": email}
        return client.post(reverse("edit_profile"), data)

    def test_address_of_the_same_account_type_is_refused(self, individual, investor):
        UserProfile.objects.filter(user=investor).update(category=individual.profile.category)
        response = self.edit(as_user(individual), investor.email.upper())
        assert (
            "Another account of the same type already uses this email address"
            in response.content.decode()
        )
        individual.refresh_from_db()
        assert individual.email == "ann@example.com"

    def test_new_address_must_be_confirmed(self, individual, investor):
        client = as_user(individual)
        self.edit(client, "new@example.com")
        individual.refresh_from_db()
        assert individual.email == "ann@example.com"
        message = mail.outbox[-1]
        assert message.to == ["new@example.com"]
        path = re.search(r"https?://[^/]+(/settings/confirm-email/\S+)", message.body)[1]
        as_user(investor).get(path)  # someone else's login cannot use it
        individual.refresh_from_db()
        assert individual.email == "ann@example.com"
        client.get(path)
        individual.refresh_from_db()
        assert individual.email == "new@example.com"
        assert mail.outbox[-1].to == ["ann@example.com"]

    def test_members_who_already_share_an_address_can_log_in(self, individual, investor):
        investor.set_password("Other-Pass-5521!")
        investor.email = individual.email
        investor.save()
        for password, owner in ((PASSWORD, individual), ("Other-Pass-5521!", investor)):
            client = Client()
            client.post(reverse("login"), {"username": "ann@example.com", "password": password})
            assert client.session.get("_auth_user_id") == str(owner.pk)


def test_two_factor_login_locks_after_five_wrong_codes(individual):
    device = MFADevice.objects.create(user=individual, secret_key=pyotp.random_base32())
    device.activate()
    client = Client()
    login = {"username": "ann", "password": PASSWORD}
    assert client.post(reverse("login"), login).url == reverse("mfa:verify")
    good = pyotp.TOTP(device.secret_key).now()
    wrong = "000000" if good != "000000" else "111111"
    for _ in range(5):
        response = client.post(reverse("mfa:verify"), {"token": wrong})
    assert response.url == reverse("login")
    client.post(reverse("login"), login)
    client.post(reverse("mfa:verify"), {"token": good})
    assert "_auth_user_id" not in client.session

    MFADevice.objects.update(locked_until=timezone.now() - timedelta(seconds=1))
    client.post(reverse("login"), login)
    client.post(reverse("mfa:verify"), {"token": pyotp.TOTP(device.secret_key).now()})
    assert client.session["_auth_user_id"] == str(individual.pk)


def test_turn_two_factor_on_and_off(individual):
    client = as_user(individual)
    key = client.get(reverse("mfa:setup")).context["secret_key"]
    response = client.post(reverse("mfa:setup"), {"token": pyotp.TOTP(key).now()}, follow=True)
    assert len(response.context["backup_codes"]) == 10  # not sent back to the login
    assert client.post(reverse("mfa:disable"), {"password": PASSWORD}).url == reverse("settings")


def test_contact_details_are_private(individual, investor, staff):
    url = reverse("profile", args=["ann"])
    for text in ("+254711111111", "ann@example.com", "1 Secret Road"):
        assert text not in as_user(investor).get(url).content.decode()
        assert text in as_user(individual).get(url).content.decode()
        assert text in as_user(staff).get(url).content.decode()


def test_investor_list_is_for_members(investor, individual):
    url = reverse("marketplace:find_investors")
    assert "/login/" in Client().get(url).url
    client = as_user(individual)
    assert "Ivy" in client.get(url).content.decode()
    assert "Ivy" not in client.get(url, {"search": "ivy@example.com"}).content.decode()


def test_password_reset_gives_the_same_answer_for_every_email(individual):
    url = reverse("password_reset")
    answers = []
    for email in (individual.email, "nobody@example.com"):
        html = Client().post(url, {"email": email}).content.decode()
        answers.append("If an account exists with that email address" in html)
    assert answers == [True, True]
    assert len(mail.outbox) == 1


def test_profile_must_be_completed_first():
    client = as_user(member("nia", "individual", onboarded=False))
    assert client.get(reverse("payments:wallet_dashboard")).url == "/onboarding/complete-profile/"
    assert client.get("/").status_code == 200
    assert client.get("/about/").status_code == 200


def test_login_returns_to_the_page_asked_for(individual):
    wallet = reverse("payments:wallet_dashboard")
    login = {"username": "ann", "password": PASSWORD}
    assert Client().post(f"{reverse('login')}?next={wallet}", login).url == wallet
    response = Client().post(f"{reverse('login')}?next=https://evil.example/", login)
    assert "evil" not in response.url


# ------------------------------------------------------------------ marketplace (DEF-009 to 014, 020, 021, 035)


class TestInvesting:
    def test_invest_button_proposal_and_answer(self, investor, business, offer, isolated):
        client = as_user(investor)
        invest = reverse("marketplace:initiate_investment", args=[offer.slug])
        assert f'href="{invest}"' in client.get(offer.get_absolute_url()).content.decode()

        for amount in ("100", "20001", "9000000", "0", "-5"):
            assert client.post(invest, {"amount": amount}).status_code == 200
        assert not Investment.objects.exists()
        client.post(invest, {"amount": "15000"})
        proposal = Investment.objects.get()
        assert proposal.equity_percentage == Decimal("9.00")
        assert isolated.call_args.kwargs["args"][2] == business.email

        owner = as_user(business)
        page = reverse("marketplace:investment_proposals")
        assert "$15,000.00" in owner.get(page).content.decode()
        answer = reverse("marketplace:answer_proposal", args=[proposal.pk])
        assert client.post(answer, {"answer": "accept"}).status_code == 404  # not the investor
        owner.post(answer, {"answer": "accept"})
        proposal.refresh_from_db()
        assert proposal.status == "approved"
        assert isolated.call_args.kwargs["args"][2] == investor.email
        assert offer.amount_remaining == 5000

    def test_a_round_cannot_be_accepted_twice_over(self, investor, business, offer):
        for amount in (15000, 15000):
            Investment.objects.create(
                investor=investor,
                business=business,
                opportunity=offer,
                amount=amount,
                equity_percentage=9,
            )
        owner = as_user(business)
        for proposal in Investment.objects.all():
            owner.post(
                reverse("marketplace:answer_proposal", args=[proposal.pk]), {"answer": "accept"}
            )
        assert Investment.objects.filter(status="approved").count() == 1

    def test_expired_offer_is_hidden_and_closed(self, investor, offer):
        InvestmentOpportunity.objects.update(deadline=timezone.localdate() - timedelta(days=1))
        client = as_user(investor)
        assert "Solar Round" not in (
            client.get(reverse("marketplace:browse_opportunities")).content.decode()
        )
        client.post(
            reverse("marketplace:initiate_investment", args=[offer.slug]), {"amount": "600"}
        )
        assert not Investment.objects.exists()


class TestJobs:
    def test_apply_track_and_answer(self, individual, business, job, isolated):
        client = as_user(individual)
        apply_url = reverse("marketplace:apply_job", args=[job.slug])
        assert f'href="{apply_url}"' in client.get(job.get_absolute_url()).content.decode()
        client.post(apply_url, {"cover_letter": "Hi", "resume": pdf("cv.exe")})
        assert not JobApplication.objects.exists()
        for _ in range(2):
            client.post(apply_url, {"cover_letter": "Hi", "resume": pdf("cv.pdf")})
        application = JobApplication.objects.get()
        job.refresh_from_db()
        assert job.applications_count == 1
        assert "Driver" in client.get(reverse("marketplace:my_applications")).content.decode()

        owner = as_user(business)
        page = reverse("marketplace:job_applications", args=[job.slug])
        assert "Ann" in owner.get(page).content.decode()
        owner.post(
            reverse("marketplace:update_application_status", args=[application.pk]),
            {"status": "interview"},
        )
        application.refresh_from_db()
        assert application.status == "interview"
        assert isolated.call_args.kwargs["args"][2] == individual.email

    def test_cannot_apply_to_own_or_closed_job(self, individual, business, job):
        url = reverse("marketplace:apply_job", args=[job.slug])
        data = {"cover_letter": "Hi", "resume": pdf("cv.pdf")}
        as_user(business).post(url, data)
        JobOpportunity.objects.update(status="closed")
        as_user(individual).post(url, {**data, "resume": pdf("cv.pdf")})
        assert not JobApplication.objects.exists()


class TestPublishing:
    def offer_data(self, **changes):
        return {
            "title": "New",
            "description": "d",
            "industry": "Energy",
            "investment_type": "equity",
            "amount_seeking": "20000",
            "minimum_investment": "500",
            "equity_percentage": "12",
            "stage": "seed",
            "deadline": timezone.localdate() + timedelta(days=10),
            **changes,
        }

    def job_data(self, **changes):
        return {
            "title": "New",
            "description": "d",
            "requirements": "r",
            "responsibilities": "r",
            "job_type": "full_time",
            "experience_level": "mid",
            "location": "Nairobi",
            "salary_currency": "USD",
            "deadline": timezone.localdate() + timedelta(days=10),
            **changes,
        }

    def test_only_verified_businesses_publish(self, business, investor, individual):
        unverified = member("bea", "business", verified=False)
        for user in (investor, individual, unverified):
            client = as_user(user)
            client.post(reverse("marketplace:post_investment_opportunity"), self.offer_data())
            client.post(reverse("marketplace:post_job_opportunity"), self.job_data())
        assert not InvestmentOpportunity.objects.exists() and not JobOpportunity.objects.exists()
        client = as_user(business)
        client.post(reverse("marketplace:post_investment_opportunity"), self.offer_data())
        client.post(reverse("marketplace:post_job_opportunity"), self.job_data())
        assert InvestmentOpportunity.objects.count() == JobOpportunity.objects.count() == 1

    @pytest.mark.parametrize(
        "changes",
        [{"deadline": "2020-01-01"}, {"minimum_investment": "20001"}, {"amount_seeking": "-1"}],
    )
    def test_impossible_offers_are_refused(self, business, changes):
        url = reverse("marketplace:post_investment_opportunity")
        assert as_user(business).post(url, self.offer_data(**changes)).status_code == 200
        assert not InvestmentOpportunity.objects.exists()

    def test_maximum_salary_below_minimum_is_refused(self, business):
        data = self.job_data(salary_min="100", salary_max="50")
        as_user(business).post(reverse("marketplace:post_job_opportunity"), data)
        assert not JobOpportunity.objects.exists()

    def test_own_lists_close_and_delete(self, business, investor, offer, job):
        client = as_user(business)
        assert "Solar Round" in client.get(reverse("marketplace:my_opportunities")).content.decode()
        assert "Driver" in client.get(reverse("marketplace:my_jobs")).content.decode()
        client.post(reverse("marketplace:toggle_job", args=[job.slug]))
        job.refresh_from_db()
        assert job.status == "closed"
        delete = reverse("marketplace:delete_job", args=[job.slug])
        assert client.get(delete).status_code == 200
        client.post(delete)
        assert not JobOpportunity.objects.exists()

        Investment.objects.create(
            investor=investor, business=business, opportunity=offer, amount=600, equity_percentage=1
        )
        client.post(reverse("marketplace:delete_opportunity", args=[offer.slug]))
        assert InvestmentOpportunity.objects.exists()  # the investor's record depends on it

    def test_uploaded_business_files_are_kept(self, business):
        data = {
            "company_name": "Bob Ltd",
            "industry": "Technology",
            "company_size": "1-10",
            "funding_stage": "seed",
        }
        url, client = reverse("marketplace:update_business_profile"), as_user(business)
        client.post(url, {**data, "pitch_deck": pdf("page.html")})
        client.post(url, {**data, "business_plan": pdf("plan.pdf")})
        profile = BusinessProfile.objects.get(user=business)
        assert profile.business_plan.name.endswith(".pdf") and not profile.pitch_deck


def test_save_and_remove_items(individual, business, offer, job):
    client = as_user(individual)
    url = reverse("marketplace:save_item")
    items = {
        "businessprofile": business.business_profile,
        "investmentopportunity": offer,
        "jobopportunity": job,
    }
    for kind, item in items.items():
        data = {"content_type": kind, "object_id": item.pk}
        assert client.post(url, data).json()["saved"] is True
    html = client.get(reverse("marketplace:my_saved_items")).content.decode()
    assert "Bob Ltd" in html and "Solar Round" in html and "Driver" in html
    assert client.post(url, data).json()["saved"] is False
    assert SavedItem.objects.count() == 2
    assert client.post(url, {"content_type": "user", "object_id": "1"}).status_code == 400
    assert client.post(url, {"content_type": "jobopportunity", "object_id": "x"}).status_code == 400


def test_browse_pages_use_few_queries(individual, django_assert_max_num_queries):
    for number in range(30):
        owner = User.objects.create_user(f"co{number}")
        BusinessProfile.objects.update_or_create(
            user=owner, defaults={"company_name": f"Co {number:02}", "industry": "Technology"}
        )
    client = as_user(individual)
    url = reverse("marketplace:browse_businesses")
    with django_assert_max_num_queries(30):
        response = client.get(url)
    assert len(response.context["businesses"]) == 24
    assert "Page 1 of 2" in response.content.decode()


# ------------------------------------------------------------------ staff and reports (DEF-016 to 019, 036, 037, 046)


def test_open_a_dispute_with_evidence(individual):
    payment = Transaction.objects.create(
        user=individual,
        wallet=individual.wallet,
        transaction_type="deposit",
        amount=40,
        status="completed",
        payment_gateway="pesapal",
    )
    url = reverse("payments:create_dispute", args=[payment.transaction_id])
    data = {"reason": "duplicate", "description": "Charged twice"}
    client = as_user(individual)
    client.post(url, {**data, "evidence_files": pdf("page.html")})
    assert not PaymentDispute.objects.exists()
    client.post(url, {**data, "evidence_files": pdf("receipt.pdf")})
    dispute = PaymentDispute.objects.get()
    assert dispute.sla_deadline > timezone.now()
    assert client.get("/media/" + dispute.evidence_files).status_code == 200


def test_business_finance_page_and_reports(business, investor, offer):
    Investment.objects.create(
        investor=investor,
        business=business,
        opportunity=offer,
        amount=1000,
        equity_percentage=1,
        status="active",
    )
    client = as_user(business)
    response = client.get(reverse("payments:business_financial_dashboard"))
    assert response.context["total_raised"] == 1000
    assert response.context["operational_funds_derived"] == 800
    for kind in ("csv", "pdf"):
        export = client.get(reverse("payments:export_report"), {"type": "business", "format": kind})
        assert export.status_code == 200 and export.content


def test_escalations_and_kyc_decisions(investor, staff):
    escalation = KYCEscalation.objects.create(
        user=investor, reason="other", description="Please check"
    )
    client = as_user(staff)
    assert client.get(reverse("kyc:staff_escalation_list")).status_code == 200
    detail = reverse("kyc:staff_resolve_escalation", args=[escalation.pk])
    assert client.get(detail).status_code == 200
    client.post(detail, {"action": "resolve", "resolution_notes": "fine"})
    escalation.refresh_from_db()
    assert escalation.status == "resolved"

    document = KYCDocument.objects.create(
        user=investor, document_type="national_id", document_file=pdf("id.pdf")
    )
    response = client.post(
        reverse("kyc:staff_review_document", args=[document.pk]),
        {"action": "approve", "verification_notes": "ok"},
        follow=True,
    )
    assert "approved" in texts(response) and "Error" not in texts(response)
    assert AuditLog.objects.filter(metadata__object_key=str(document.pk)).exists()


def test_small_staff_pages(staff, individual, admin_client):
    assert as_user(individual).get(reverse("audit:login_history_list")).status_code == 200
    page = reverse("staff_users_list")
    assert admin_client.get(page, {"joined_from": "bad", "q": "\x00"}).status_code == 200
    assert Client().get(reverse("marketplace:browse_jobs"), {"search": "\x00"}).status_code == 200
    for model in ("investmentopportunity", "jobopportunity"):
        assert admin_client.get(reverse(f"admin:marketplace_{model}_add")).status_code == 200


# ------------------------------------------------------------------ dashboards and data rights (DEF-028, 033, 045, 047)


def test_dashboards_show_real_numbers_to_the_right_member(business, investor, individual, offer):
    BusinessProfile.objects.filter(user=business).update(profile_views=16)
    assert as_user(business).get(reverse("business_dashboard")).context["profile_views"] == 16
    html = as_user(investor).get(reverse("investor_dashboard")).content.decode()
    assert "Solar Round" in html
    assert as_user(individual).get(reverse("business_dashboard")).url == reverse("dashboard")


def test_deposit_needs_the_terms_and_explains_a_refusal(individual):
    url, client = reverse("payments:deposit_initiate"), as_user(individual)
    html = client.post(url, {"amount": "0", "payment_gateway": "pesapal"}).content.decode()
    assert "Please accept the terms and conditions." in html
    assert "Ensure this value is greater than or equal to" in html


def test_download_my_data(individual, job):
    JobApplication.objects.create(
        job=job, applicant=individual, cover_letter="My letter", resume=pdf("cv.pdf")
    )
    data = json.loads(as_user(individual).post(reverse("download_my_data")).content)
    assert data["profile"]["phone"] == "+254711111111"
    assert data["payments"]["wallet"]["balance"] == "100.00"
    assert data["marketplace"]["job_applications"][0]["cover_letter"] == "My letter"


def test_delete_my_account_keeps_payments_without_the_name(investor, individual):
    from gdpr.models import DataDeletionRequest
    from gdpr.services.data_deletion_service import DataDeletionService

    client = as_user(individual)
    url = reverse("request_deletion")
    client.post(url, {"password": PASSWORD, "confirm": "DELETE"})
    assert not DataDeletionRequest.objects.exists()  # there is money in the wallet

    WalletService.transfer_funds(individual.wallet, investor.wallet, Decimal("100"))
    client.post(url, {"password": "wrong", "confirm": "DELETE"})
    assert not DataDeletionRequest.objects.exists()
    client.post(url, {"password": PASSWORD, "confirm": "DELETE"})
    request = DataDeletionRequest.objects.get()

    DataDeletionRequest.objects.update(grace_period_end=timezone.now() - timedelta(seconds=1))
    assert DataDeletionService.process_deletion_request(request.pk)
    individual.refresh_from_db()
    assert individual.email == "" and not individual.is_active
    assert not UserProfile.objects.filter(user=individual).exists()
    assert Transaction.objects.filter(user=individual).count() == 1
    received = Transaction.objects.get(user=investor)
    assert "ann" not in json.dumps(received.metadata)
    request.refresh_from_db()
    assert "ann" not in f"{request.username}{request.email}{json.dumps(request.data_removed)}"
    assert not client.get("/").wsgi_request.user.is_authenticated


def test_gallery_viewer_loads_the_library_it_needs():
    html = Client().get(reverse("core:gallery")).content.decode()
    assert "lightbox-plus-jquery.min.js" in html


def test_visitor_cannot_choose_their_own_address(settings, rf):
    from core.middleware import RealClientIPMiddleware

    settings.BEHIND_NGINX = True
    seen = RealClientIPMiddleware(lambda request: request.META)
    meta = seen(rf.get("/", HTTP_X_REAL_IP="41.90.1.2", HTTP_X_FORWARDED_FOR="garbage, 41.90.1.2"))
    assert meta["REMOTE_ADDR"] == meta["HTTP_X_FORWARDED_FOR"] == "41.90.1.2"
    assert seen(rf.get("/", HTTP_X_REAL_IP="nonsense"))["REMOTE_ADDR"] == "127.0.0.1"


def test_registration_needs_and_records_consent():
    url = reverse("onboarding:register")
    category = Category.objects.get_or_create(slug="investor", defaults={"name": "Investor"})[0]
    data = {
        "first_name": "New",
        "last_name": "Member",
        "email": "new@example.com",
        "category": category.pk,
        "password": PASSWORD,
        "password_confirm": PASSWORD,
    }
    assert "Please accept the terms" in Client().post(url, data).content.decode()
    assert not User.objects.filter(email="new@example.com").exists()
    # The name this member would get is taken (an account was deleted since)
    User.objects.create_user(f"new{User.objects.count() + 1}", "old@example.com", PASSWORD)
    response = Client().post(url, {**data, "gdpr_consent": "on"})
    assert response.status_code == 302, [
        response.context["form"].errors,
        [str(message) for message in response.context["messages"]],
    ]
    profile = UserProfile.objects.get(user__email="new@example.com")
    assert profile.gdpr_consent and profile.gdpr_consent_date and profile.gdpr_consent_ip


def test_registration_is_limited():
    client = Client()
    for _ in range(11):
        response = client.post(reverse("onboarding:register"), {})
    assert "Too many registrations" in response.content.decode()


def test_create_roles_command():
    from django.core.management import call_command

    from accounts.models import Role

    call_command("create_roles", stdout=io.StringIO())
    assert Role.objects.get(name="Director").can_view_executive_dashboard
    assert not Role.objects.get(name="Staff Member").can_manage_users


def test_every_template_compiles():
    """A template with a mistake fails only when somebody opens that page."""
    broken = []
    base = Path(site_settings.BASE_DIR)
    folders = [base / "templates", *map(Path, get_app_template_dirs("templates"))]
    for folder in folders:
        if base not in folder.parents or "site-packages" in folder.parts:
            continue
        for file in folder.rglob("*.html"):
            try:
                get_template(file.relative_to(folder).as_posix())
            except TemplateSyntaxError as error:
                broken.append(f"{file}: {error}")
    assert broken == []


class TestDisputeDecision:
    @pytest.fixture
    def dispute(self, individual):
        wallet = Wallet.objects.get_or_create(user=individual)[0]
        payment = Transaction.objects.create(
            user=individual,
            wallet=wallet,
            transaction_type="deposit",
            amount=Decimal("40.00"),
            status="completed",
        )
        return PaymentDispute.objects.create(
            user=individual,
            transaction=payment,
            reason="duplicate",
            description="Charged twice",
            amount_disputed=Decimal("40.00"),
            evidence_files="disputes/a/one.pdf,disputes/a/two.pdf",
        )

    def test_staff_can_open_it_with_the_evidence(self, staff, dispute):
        page = as_user(staff).get(reverse("payments:staff_resolve_dispute", args=[dispute.id]))
        assert page.status_code == 200
        assert "/media/disputes/a/two.pdf" in page.content.decode()

    @pytest.mark.parametrize("refund", ["-1", "40.01", "NaN", "lots"])
    def test_impossible_refund_is_refused(self, staff, dispute, refund):
        as_user(staff).post(
            reverse("payments:staff_resolve_dispute", args=[dispute.id]),
            {"status": "closed", "refund_amount": refund},
        )
        dispute.refresh_from_db()
        assert dispute.status == "open" and dispute.amount_refunded == 0

    def test_only_a_final_decision_is_dated(self, staff, dispute):
        url = reverse("payments:staff_resolve_dispute", args=[dispute.id])
        as_user(staff).post(url, {"status": "under_review", "refund_amount": ""})
        dispute.refresh_from_db()
        assert dispute.status == "under_review" and dispute.resolved_at is None
        as_user(staff).post(url, {"status": "resolved_favor_user", "refund_amount": "40"})
        dispute.refresh_from_db()
        assert dispute.resolved_at and dispute.amount_refunded == 40


@pytest.mark.parametrize("action, words", [("approve", "approved"), ("reject", "Reason: blurry")])
def test_member_is_emailed_about_the_document_decision(isolated, individual, staff, action, words):
    document = KYCDocument.objects.create(
        user=individual, document_type="national_id", document_file="kyc_documents/id.png"
    )
    as_user(staff).post(
        reverse("kyc:staff_review_document", args=[document.id]),
        {"action": action, "verification_notes": "blurry"},
    )
    _, body, email = isolated.call_args.kwargs["args"]
    assert email == individual.email and words in body
