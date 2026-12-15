"""
Pesapal integration tests.

Every network call to Pesapal is mocked. The callback rules under test:
- verify callbacks against the provider (GetTransactionStatus), never the payload
- validate the merchant reference / tracking id and the verified amount + currency
- restrict IPN source IPs when an allowlist is configured
- idempotent: duplicate notifications never credit twice
- never mark a payment successful from an unverified payload
"""

import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from django.utils import timezone

from payments.forms import DepositForm, SubscriptionPaymentForm
from payments.models import (
    FraudAlert,
    Invoice,
    SubscriptionPlan,
    Transaction,
    UserSubscription,
    Wallet,
)
from payments.services import pesapal_flow
from payments.services.pesapal_service import PesapalError, PesapalGateway
from payments.services.retry_service import PaymentRetryService

TRACKING_ID = "b945e4af-80a5-4ec1-8706-e03f8332fb04"
REDIRECT_URL = (
    "https://cybqa.pesapal.com/pesapaliframe/PesapalIframe3/Index/?OrderTrackingId=" + TRACKING_ID
)
LEGACY = ["stripe", "paypal", "mpesa", "cashapp", "venmo"]


# ----------------------------------------------------------------------------- fixtures


@pytest.fixture(autouse=True)
def pesapal_settings(settings):
    settings.ENABLE_PESAPAL = True
    settings.PESAPAL_ENVIRONMENT = "sandbox"
    settings.PESAPAL_CONSUMER_KEY = "test-key"
    settings.PESAPAL_CONSUMER_SECRET = "test-secret"
    settings.PESAPAL_IPN_ID = "ipn-123"
    settings.PESAPAL_CURRENCY = "USD"
    settings.PESAPAL_IPN_ALLOWED_IPS = []
    settings.SITE_URL = "https://biasharabridges.com"
    for name in LEGACY:
        setattr(settings, f"ENABLE_{name.upper()}", False)
    cache.clear()  # token cache and rate-limit counters
    yield settings
    cache.clear()


@pytest.fixture(autouse=True)
def no_email_tasks():
    with mock.patch("payments.tasks.send_deposit_confirmation.delay") as delay:
        yield delay


@pytest.fixture
def user(db):
    u = User.objects.create_user(
        username="pesapal_buyer",
        email="buyer@example.com",
        password="pass12345!",
        first_name="Pat",
        last_name="Buyer",
    )
    return u


@pytest.fixture
def other_user(db):
    return User.objects.create_user(
        username="someone_else", email="else@example.com", password="pass12345!"
    )


@pytest.fixture
def plan(db):
    return SubscriptionPlan.objects.create(
        name="Pesapal Test Plan",
        slug="pesapal-test-plan",
        description="Plan used by the Pesapal tests",
        price=Decimal("25.00"),
        duration_days=30,
        features=[],
    )


def make_txn(user, amount="50.00", status="pending", tracking=TRACKING_ID, **meta):
    wallet, _ = Wallet.objects.get_or_create(user=user)
    return Transaction.objects.create(
        user=user,
        wallet=wallet,
        transaction_type="deposit",
        amount=Decimal(amount),
        currency="USD",
        payment_gateway="pesapal",
        gateway_transaction_id=tracking,
        status=status,
        metadata={"purpose": "deposit", **meta},
    )


def verified(status="completed", amount="50.00", currency="USD", reference=None, code=1):
    codes = {"completed": 1, "failed": 2, "reversed": 3, "pending": 0}
    return {
        "status": status,
        "status_code": codes.get(status, code),
        "description": status.upper(),
        "amount": Decimal(amount) if amount is not None else None,
        "currency": currency,
        "merchant_reference": reference or "",
        "confirmation_code": "6513008693186320103009",
        "payment_method": "MpesaKE",
        "payment_account": "2547xxxx123",
        "message": "",
        "raw": {},
    }


def patch_status(result=None, side_effect=None):
    return mock.patch.object(
        PesapalGateway, "get_transaction_status", return_value=result, side_effect=side_effect
    )


def ipn(client, txn, method="post", tracking=None, reference=None, **extra):
    data = {
        "OrderTrackingId": tracking or txn.gateway_transaction_id,
        "OrderMerchantReference": reference or txn.transaction_id,
        "OrderNotificationType": "IPNCHANGE",
    }
    url = reverse("payments:pesapal_ipn")
    if method == "get":
        return client.get(url, data, **extra)
    return client.post(url, json.dumps(data), content_type="application/json", **extra)


def balance(user):
    return Wallet.objects.get(user=user).balance


# ----------------------------------------------------------------------------- API client


class FakeResponse:
    def __init__(self, status_code, data):
        self.status_code = status_code
        self._data = data

    def json(self):
        return self._data


@pytest.mark.django_db
class TestPesapalClient:
    def test_token_is_requested_once_and_cached(self):
        calls = []

        def fake_request(method, url, **kw):
            calls.append((method, url, kw.get("headers", {}).get("Authorization")))
            if url.endswith("/Auth/RequestToken"):
                return FakeResponse(200, {"token": "tok-1", "status": "200"})
            return FakeResponse(200, [])

        gateway = PesapalGateway.from_settings()
        with mock.patch("payments.services.pesapal_service.requests.request", fake_request):
            gateway.list_ipns()
            gateway.list_ipns()

        token_calls = [c for c in calls if c[1].endswith("/Auth/RequestToken")]
        assert len(token_calls) == 1
        assert calls[0][1] == "https://cybqa.pesapal.com/pesapalv3/api/Auth/RequestToken"
        assert all(c[2] == "Bearer tok-1" for c in calls if "GetIpnList" in c[1])

    def test_submit_order_sends_expected_payload(self):
        sent = {}

        def fake_request(method, url, **kw):
            if url.endswith("/Auth/RequestToken"):
                return FakeResponse(200, {"token": "tok"})
            sent.update(kw["json"])
            return FakeResponse(
                200,
                {
                    "order_tracking_id": TRACKING_ID,
                    "merchant_reference": "TXN-20261107120000-ABC123",
                    "redirect_url": REDIRECT_URL,
                    "status": "200",
                },
            )

        with mock.patch("payments.services.pesapal_service.requests.request", fake_request):
            result = PesapalGateway.from_settings().submit_order(
                merchant_reference="TXN-20261107120000-ABC123",
                amount=Decimal("12.5"),
                currency="USD",
                description="x" * 150,
                callback_url="https://biasharabridges.com/payments/pesapal/return/",
                notification_id="ipn-123",
                billing_address={"email_address": "a@b.co", "phone_number": ""},
            )

        assert result == {"order_tracking_id": TRACKING_ID, "redirect_url": REDIRECT_URL}
        assert sent["id"] == "TXN-20261107120000-ABC123"
        assert sent["amount"] == 12.5
        assert sent["notification_id"] == "ipn-123"
        assert len(sent["description"]) == 100
        assert sent["billing_address"] == {"email_address": "a@b.co"}

    def test_submit_order_refuses_non_pesapal_redirect(self):
        def fake_request(method, url, **kw):
            if url.endswith("/Auth/RequestToken"):
                return FakeResponse(200, {"token": "tok"})
            return FakeResponse(
                200, {"order_tracking_id": TRACKING_ID, "redirect_url": "https://evil.example/pay"}
            )

        with mock.patch("payments.services.pesapal_service.requests.request", fake_request):
            with pytest.raises(PesapalError):
                PesapalGateway.from_settings().submit_order(
                    merchant_reference="TXN-20261107120000-ABC123",
                    amount=Decimal("1"),
                    currency="USD",
                    description="d",
                    callback_url="https://biasharabridges.com/x",
                    notification_id="ipn-123",
                    billing_address={"email_address": "a@b.co"},
                )

    @pytest.mark.parametrize(
        "code,expected", [(0, "pending"), (1, "completed"), (2, "failed"), (3, "reversed")]
    )
    def test_status_codes_are_normalised(self, code, expected):
        body = {
            "payment_method": "Visa",
            "amount": 100,
            "confirmation_code": "123",
            "payment_status_description": "X",
            "status_code": code,
            "merchant_reference": "TXN-20261107120000-ABC123",
            "currency": "usd",
            # Unpaid orders carry an informational error; it must not raise.
            "error": {
                "error_type": "api_error",
                "code": "payment_details_not_found",
                "message": "Pending Payment",
            },
            "status": "500",
        }

        def fake_request(method, url, **kw):
            if url.endswith("/Auth/RequestToken"):
                return FakeResponse(200, {"token": "tok"})
            assert kw["params"] == {"orderTrackingId": TRACKING_ID}
            return FakeResponse(200, body)

        with mock.patch("payments.services.pesapal_service.requests.request", fake_request):
            result = PesapalGateway.from_settings().get_transaction_status(TRACKING_ID)

        assert result["status"] == expected
        assert result["amount"] == Decimal("100.00")
        assert result["currency"] == "USD"

    def test_http_error_raises(self):
        def fake_request(method, url, **kw):
            return FakeResponse(401, {"error": {"code": "invalid_consumer_key"}})

        with mock.patch("payments.services.pesapal_service.requests.request", fake_request):
            with pytest.raises(PesapalError):
                PesapalGateway.from_settings().list_ipns()

    def test_generic_process_payment_is_refused(self):
        with pytest.raises(NotImplementedError):
            PesapalGateway.from_settings().process_payment(Decimal("1"), "USD", {})


# ----------------------------------------------------------------------------- checkout


@pytest.mark.django_db
class TestCheckout:
    def test_deposit_creates_pending_order_and_redirects_to_pesapal(self, client, user):
        client.force_login(user)
        order = {"order_tracking_id": TRACKING_ID, "redirect_url": REDIRECT_URL}
        with mock.patch.object(PesapalGateway, "submit_order", return_value=order) as submit:
            response = client.post(
                reverse("payments:deposit_initiate"),
                {"amount": "40.00", "payment_gateway": "pesapal", "terms_accepted": "on"},
            )

        txn = Transaction.objects.get(user=user, payment_gateway="pesapal")
        # Stays on our site: our checkout page embeds Pesapal's form.
        assert response.status_code == 302
        assert response.url == reverse("payments:pesapal_checkout", args=[txn.transaction_id])
        assert txn.metadata["pesapal_redirect_url"] == REDIRECT_URL
        assert txn.status == "pending"
        assert txn.amount == Decimal("40.00")
        assert txn.gateway_transaction_id == TRACKING_ID
        kwargs = submit.call_args.kwargs
        assert kwargs["merchant_reference"] == txn.transaction_id
        assert kwargs["notification_id"] == "ipn-123"
        assert kwargs["callback_url"] == "https://biasharabridges.com/payments/pesapal/return/"
        assert kwargs["billing_address"]["email_address"] == "buyer@example.com"
        assert balance(user) == Decimal("0.00")  # nothing credited before verification

    def test_missing_keys_shows_error_and_calls_nothing(self, client, user, settings):
        settings.PESAPAL_CONSUMER_KEY = ""
        client.force_login(user)
        with mock.patch.object(PesapalGateway, "submit_order") as submit:
            response = client.post(
                reverse("payments:deposit_initiate"),
                {"amount": "40.00", "payment_gateway": "pesapal", "terms_accepted": "on"},
            )
        assert response.status_code == 302
        assert response.url == reverse("payments:deposit_initiate")
        submit.assert_not_called()
        assert not Transaction.objects.filter(user=user).exists()

    def test_currency_mismatch_is_refused(self, client, user, settings):
        settings.PESAPAL_CURRENCY = "KES"
        client.force_login(user)
        with mock.patch.object(PesapalGateway, "submit_order") as submit:
            client.post(
                reverse("payments:deposit_initiate"),
                {"amount": "40.00", "payment_gateway": "pesapal", "terms_accepted": "on"},
            )
        submit.assert_not_called()
        assert not Transaction.objects.filter(user=user).exists()

    def test_order_error_marks_transaction_failed(self, client, user):
        client.force_login(user)
        with mock.patch.object(PesapalGateway, "submit_order", side_effect=PesapalError("down")):
            response = client.post(
                reverse("payments:deposit_initiate"),
                {"amount": "40.00", "payment_gateway": "pesapal", "terms_accepted": "on"},
            )
        assert response.url == reverse("payments:deposit_initiate")
        txn = Transaction.objects.get(user=user)
        assert txn.status == "failed"


# ----------------------------------------------------------------------------- IPN


@pytest.mark.django_db
class TestIPN:
    def test_verified_completed_payment_credits_wallet_once(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(reference=txn.transaction_id)) as status:
            first = ipn(client, txn)
            second = ipn(client, txn)  # duplicate delivery
            third = ipn(client, txn, method="get")

        assert first.status_code == 200
        assert first.json() == {
            "orderNotificationType": "IPNCHANGE",
            "orderTrackingId": TRACKING_ID,
            "orderMerchantReference": txn.transaction_id,
            "status": 200,
        }
        assert second.status_code == 200 and third.status_code == 200
        status.assert_called_with(TRACKING_ID)  # verified independently, every time
        assert balance(user) == Decimal("50.00")  # credited exactly once
        txn.refresh_from_db()
        assert txn.status == "completed"
        assert txn.metadata["pesapal_confirmation_code"] == "6513008693186320103009"
        assert txn.metadata["verified_via"] == "ipn"

    def test_payload_claims_are_ignored_without_verification(self, client, user):
        txn = make_txn(user)
        body = {
            "OrderTrackingId": TRACKING_ID,
            "OrderMerchantReference": txn.transaction_id,
            "OrderNotificationType": "IPNCHANGE",
            "status": "COMPLETED",
            "payment_status_description": "Completed",
            "amount": "50.00",
        }
        with patch_status(verified(status="pending", reference=txn.transaction_id)):
            response = client.post(
                reverse("payments:pesapal_ipn"), json.dumps(body), content_type="application/json"
            )
        assert response.status_code == 200
        assert balance(user) == Decimal("0.00")
        txn.refresh_from_db()
        assert txn.status == "pending"

    def test_tracking_id_must_belong_to_reference(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(reference=txn.transaction_id)) as status:
            response = ipn(client, txn, tracking="aaaaaaaa-0000-0000-0000-000000000000")
        assert response.status_code == 404
        status.assert_not_called()
        assert balance(user) == Decimal("0.00")

    def test_unknown_reference_is_rejected(self, client, user):
        txn = make_txn(user)
        with patch_status(verified()) as status:
            response = ipn(client, txn, reference="TXN-20990101000000-FFFFFF")
        assert response.status_code == 404
        status.assert_not_called()

    def test_malformed_ids_are_rejected(self, client, user):
        txn = make_txn(user)
        with patch_status(verified()) as status:
            response = ipn(client, txn, reference="'; DROP TABLE x; --")
        assert response.status_code == 400
        status.assert_not_called()

    @pytest.mark.parametrize("amount,currency", [("5.00", "USD"), ("50.00", "KES")])
    def test_amount_or_currency_mismatch_is_held_not_credited(self, client, user, amount, currency):
        txn = make_txn(user)
        with patch_status(verified(amount=amount, currency=currency, reference=txn.transaction_id)):
            ipn(client, txn)
            ipn(client, txn)
        assert balance(user) == Decimal("0.00")
        txn.refresh_from_db()
        assert txn.status == "failed"
        assert txn.metadata["pesapal_review"]["reason"] == "amount_or_currency_mismatch"
        assert FraudAlert.objects.filter(transaction=txn, alert_type="amount").count() == 1

    def test_held_payment_is_not_credited_even_if_pesapal_later_matches(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(amount="5.00", reference=txn.transaction_id)):
            ipn(client, txn)
        with patch_status(verified(reference=txn.transaction_id)):
            ipn(client, txn)
        assert balance(user) == Decimal("0.00")

    def test_pesapal_reference_mismatch_is_flagged(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(reference="TXN-20990101000000-AAAAAA")):
            response = ipn(client, txn)
        assert response.status_code == 200
        assert balance(user) == Decimal("0.00")
        assert FraudAlert.objects.filter(transaction=txn).count() == 1

    def test_failed_payment_marks_failed(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(status="failed", reference=txn.transaction_id)):
            ipn(client, txn)
        txn.refresh_from_db()
        assert txn.status == "failed"
        assert balance(user) == Decimal("0.00")

    def test_pending_status_leaves_transaction_pending(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(status="pending", reference=txn.transaction_id)):
            response = ipn(client, txn)
        assert response.json()["status"] == 200
        txn.refresh_from_db()
        assert txn.status == "pending"

    def test_verification_outage_returns_500_and_changes_nothing(self, client, user):
        txn = make_txn(user)
        with patch_status(side_effect=PesapalError("timeout")):
            response = ipn(client, txn)
        assert response.status_code == 500
        assert response.json()["status"] == 500
        txn.refresh_from_db()
        assert txn.status == "pending"

    @pytest.mark.parametrize("prior", ["failed", "cancelled"])
    def test_completion_after_failed_or_expired_attempt_is_credited(self, client, user, prior):
        txn = make_txn(user, status=prior)
        with patch_status(verified(reference=txn.transaction_id)):
            ipn(client, txn)
        assert balance(user) == Decimal("50.00")

    def test_reversal_after_credit_raises_one_alert_and_keeps_balance(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(reference=txn.transaction_id)):
            ipn(client, txn)
        with patch_status(verified(status="reversed", reference=txn.transaction_id)):
            ipn(client, txn)
            ipn(client, txn)
        assert balance(user) == Decimal("50.00")
        assert FraudAlert.objects.filter(transaction=txn, alert_type="pattern").count() == 1

    def test_ip_allowlist_blocks_unknown_sources(self, client, user, settings):
        settings.PESAPAL_IPN_ALLOWED_IPS = ["196.201.214.10"]
        txn = make_txn(user)
        with patch_status(verified(reference=txn.transaction_id)) as status:
            blocked = ipn(client, txn, HTTP_X_REAL_IP="203.0.113.9")
            spoofed = ipn(
                client,
                txn,
                HTTP_X_REAL_IP="203.0.113.9",
                HTTP_X_FORWARDED_FOR="196.201.214.10",
            )
            status.assert_not_called()
            allowed = ipn(client, txn, HTTP_X_REAL_IP="196.201.214.10")
        assert blocked.status_code == 403
        assert spoofed.status_code == 403
        assert allowed.status_code == 200
        assert balance(user) == Decimal("50.00")

    def test_ipn_404_when_pesapal_disabled(self, client, user, settings):
        settings.ENABLE_PESAPAL = False
        txn = make_txn(user)
        assert ipn(client, txn).status_code == 404


# ----------------------------------------------------------------------------- return + status page


@pytest.mark.django_db
class TestReturnAndStatus:
    def test_return_verifies_and_redirects_to_status_page(self, client, user):
        txn = make_txn(user)
        with patch_status(verified(reference=txn.transaction_id)):
            response = client.get(
                reverse("payments:pesapal_return"),
                {
                    "OrderTrackingId": TRACKING_ID,
                    "OrderMerchantReference": txn.transaction_id,
                    "OrderNotificationType": "CALLBACKURL",
                },
            )
        assert response.status_code == 302
        assert response.url == reverse("payments:pesapal_status", args=[txn.transaction_id])
        assert balance(user) == Decimal("50.00")
        txn.refresh_from_db()
        assert txn.metadata["verified_via"] == "callback"

    def test_status_page_is_owner_only(self, client, user, other_user):
        txn = make_txn(user)
        client.force_login(other_user)
        assert (
            client.get(reverse("payments:pesapal_status", args=[txn.transaction_id])).status_code
            == 404
        )
        client.force_login(user)
        assert (
            client.get(reverse("payments:pesapal_status", args=[txn.transaction_id])).status_code
            == 200
        )

    def test_checkout_page_embeds_pesapal_form_for_owner_only(self, client, user, other_user):
        txn = make_txn(user, pesapal_redirect_url=REDIRECT_URL)
        url = reverse("payments:pesapal_checkout", args=[txn.transaction_id])
        client.force_login(other_user)
        assert client.get(url).status_code == 404
        client.force_login(user)
        response = client.get(url)
        assert response.status_code == 200
        html = response.content.decode()
        assert '<iframe id="pesapal-frame"' in html
        assert f'src="{REDIRECT_URL}"' in html
        assert "Sayari Pesapal" in html
        assert "USD 50.00" in html

    def test_checkout_page_for_finished_payment_goes_to_status(self, client, user):
        txn = make_txn(user, status="completed", pesapal_redirect_url=REDIRECT_URL)
        client.force_login(user)
        response = client.get(reverse("payments:pesapal_checkout", args=[txn.transaction_id]))
        assert response.status_code == 302
        assert response.url == reverse("payments:pesapal_status", args=[txn.transaction_id])

    def test_status_page_may_render_inside_our_own_frame(self, client, user):
        # Pesapal may finish inside the embedded iframe; DENY would blank it.
        txn = make_txn(user)
        client.force_login(user)
        response = client.get(reverse("payments:pesapal_status", args=[txn.transaction_id]))
        assert response["X-Frame-Options"] == "SAMEORIGIN"

    def test_status_poll_reverifies_pending(self, client, user):
        txn = make_txn(user)
        client.force_login(user)
        with patch_status(verified(reference=txn.transaction_id)):
            data = client.get(
                reverse("payments:pesapal_status_json", args=[txn.transaction_id])
            ).json()
        assert data["status"] == "completed"
        assert data["next_url"] == reverse("payments:wallet_dashboard")


# ----------------------------------------------------------------------------- unfinished payments


@pytest.mark.django_db
class TestUnfinishedPaymentNotice:
    def test_expiry_only_for_pending_pesapal(self, user, settings):
        settings.PESAPAL_PENDING_EXPIRY_HOURS = 24
        pending = make_txn(user)
        assert pending.pesapal_expires_at == pending.created_at + timedelta(hours=24)
        done = make_txn(user, status="completed", tracking="33333333-3333-3333-3333-333333333333")
        assert done.pesapal_expires_at is None
        manual = Transaction.objects.create(
            user=user,
            wallet=Wallet.objects.get(user=user),
            transaction_type="deposit",
            amount=Decimal("5"),
            payment_gateway="manual",
            status="pending",
        )
        assert manual.pesapal_expires_at is None

    def test_wallet_shows_unfinished_payment_with_finish_link(self, client, user):
        txn = make_txn(user, amount="10.00", pesapal_redirect_url=REDIRECT_URL)
        client.force_login(user)
        html = client.get(reverse("payments:wallet_dashboard")).content.decode()
        assert "Payment not completed" in html
        assert "USD 10.00 Sayari Pesapal payment hasn't gone through yet" in html
        assert "cancelled automatically in" in html
        assert reverse("payments:pesapal_checkout", args=[txn.transaction_id]) in html

    def test_wallet_has_no_notice_once_paid(self, client, user):
        make_txn(user, status="completed")
        client.force_login(user)
        html = client.get(reverse("payments:wallet_dashboard")).content.decode()
        assert "Payment not completed" not in html


# ----------------------------------------------------------------------------- subscriptions


@pytest.mark.django_db
class TestSubscriptions:
    def _checkout(self, client, user, plan):
        client.force_login(user)
        order = {"order_tracking_id": TRACKING_ID, "redirect_url": REDIRECT_URL}
        with mock.patch.object(PesapalGateway, "submit_order", return_value=order):
            response = client.post(
                reverse("payments:subscription_purchase", args=[plan.id]),
                {"payment_method": "pesapal"},
            )
        txn = Transaction.objects.get(user=user, payment_gateway="pesapal")
        assert response.status_code == 302
        assert response.url == reverse("payments:pesapal_checkout", args=[txn.transaction_id])
        return txn

    def test_subscription_only_activates_after_verification(self, client, user, plan):
        txn = self._checkout(client, user, plan)
        assert txn.amount == plan.price
        assert txn.metadata["purpose"] == "subscription"
        assert not UserSubscription.objects.filter(user=user).exists()

        with patch_status(verified(amount="25.00", reference=txn.transaction_id)):
            ipn(client, txn)
            ipn(client, txn)  # duplicate must not create a second subscription

        subs = UserSubscription.objects.filter(user=user)
        assert subs.count() == 1
        sub = subs.get()
        assert sub.status == "active" and sub.payment_method == "pesapal"
        assert Invoice.objects.filter(subscription=sub, status="paid").count() == 1
        # Paid once: credited by the top-up, then debited for the plan.
        assert balance(user) == Decimal("0.00")
        assert (
            Transaction.objects.filter(
                user=user, transaction_type="subscription_payment", payment_gateway="wallet"
            ).count()
            == 1
        )

    def test_existing_active_subscription_leaves_money_in_wallet(self, client, user, plan):
        txn = self._checkout(client, user, plan)
        other = SubscriptionPlan.objects.create(
            name="Other",
            slug="other",
            description="o",
            price=Decimal("1.00"),
            duration_days=30,
            features=[],
        )
        UserSubscription.objects.create(user=user, plan=other, status="active")
        with patch_status(verified(amount="25.00", reference=txn.transaction_id)):
            ipn(client, txn)
        assert balance(user) == Decimal("25.00")
        txn.refresh_from_db()
        assert "already has an active subscription" in txn.metadata["subscription_note"]

    def test_renewal_reactivates_the_same_subscription(self, client, user, plan):
        sub = UserSubscription.objects.create(user=user, plan=plan, status="expired")
        txn = Transaction.objects.create(
            user=user,
            wallet=Wallet.objects.get_or_create(user=user)[0],
            transaction_type="deposit",
            amount=plan.price,
            currency="USD",
            payment_gateway="pesapal",
            gateway_transaction_id=TRACKING_ID,
            status="pending",
            metadata={"purpose": "renewal", "subscription_id": sub.id, "plan_id": plan.id},
        )
        with patch_status(verified(amount="25.00", reference=txn.transaction_id)):
            ipn(client, txn)
        sub.refresh_from_db()
        assert sub.status == "active"
        assert UserSubscription.objects.filter(user=user).count() == 1


# ----------------------------------------------------------------------------- legacy gateways off


@pytest.mark.django_db
class TestLegacyGatewaysDisabled:
    def test_forms_offer_only_pesapal(self):
        assert [c[0] for c in DepositForm().fields["payment_gateway"].choices] == ["pesapal"]
        choices = (
            SubscriptionPaymentForm(wallet_balance=Decimal("100"), plan_price=Decimal("10"))
            .fields["payment_method"]
            .choices
        )
        assert [c[0] for c in choices] == ["wallet", "pesapal"]

    @pytest.mark.parametrize(
        "name",
        [
            "deposit_stripe",
            "deposit_paypal",
            "deposit_paypal_execute",
            "deposit_paypal_cancel",
            "deposit_mpesa",
            "deposit_mpesa_status",
            "deposit_cashapp",
            "deposit_venmo",
            # Activated subscriptions from session data alone; must stay closed.
            "subscription_payment_complete",
        ],
    )
    def test_legacy_views_return_404(self, client, user, name):
        client.force_login(user)
        assert client.get(reverse(f"payments:{name}")).status_code == 404

    @pytest.mark.parametrize("name", [f"{g}_webhook" for g in LEGACY])
    def test_legacy_webhooks_return_404(self, client, name):
        assert (
            client.post(
                reverse(f"payments:{name}"), "{}", content_type="application/json"
            ).status_code
            == 404
        )

    def test_deposit_page_shows_only_pesapal(self, client, user):
        client.force_login(user)
        html = client.get(reverse("payments:deposit_initiate")).content.decode()
        assert 'value="pesapal"' in html
        for gateway in ("stripe", "paypal", "mpesa"):
            assert f'value="{gateway}"' not in html

    def test_subscription_page_preselects_pesapal_when_wallet_is_short(self, client, user, plan):
        client.force_login(user)
        html = client.get(
            reverse("payments:subscription_purchase", args=[plan.id])
        ).content.decode()
        assert 'value="pesapal" checked' in html
        assert 'id="pesapalSection"' in html
        assert "$0.00, but this plan costs $25.00" in html  # real balance, not blank
        for gateway in ("stripe", "paypal", "mpesa"):
            assert f'value="{gateway}"' not in html

    def test_legacy_view_works_again_when_flag_is_on(self, client, user, settings):
        settings.ENABLE_MPESA = True
        client.force_login(user)
        # Not a 404 any more (it redirects because there is no deposit in session).
        assert client.get(reverse("payments:deposit_mpesa")).status_code == 302


# ----------------------------------------------------------------------------- background tasks


@pytest.mark.django_db
class TestBackgroundTasks:
    def test_timeout_cancel_skips_pesapal(self, user):
        from payments.tasks import cancel_old_pending_transactions

        pesapal_txn = make_txn(user)
        manual = Transaction.objects.create(
            user=user,
            wallet=Wallet.objects.get_or_create(user=user)[0],
            transaction_type="deposit",
            amount=Decimal("5"),
            payment_gateway="manual",
            status="pending",
        )
        old = timezone.now() - timedelta(hours=2)
        Transaction.objects.filter(pk__in=[pesapal_txn.pk, manual.pk]).update(created_at=old)

        cancel_old_pending_transactions()

        pesapal_txn.refresh_from_db()
        manual.refresh_from_db()
        assert pesapal_txn.status == "pending"
        assert manual.status == "cancelled"

    def test_retry_service_never_retries_pesapal(self, user):
        txn = make_txn(user)
        assert PaymentRetryService.can_retry(txn)[0] is False
        assert txn not in PaymentRetryService.get_transactions_to_retry()

    def test_reconcile_credits_expires_and_settles(self, user, plan, settings):
        settings.PESAPAL_PENDING_EXPIRY_HOURS = 24
        paid = make_txn(user, tracking="11111111-1111-1111-1111-111111111111")
        stale = make_txn(user, amount="7.00", tracking="22222222-2222-2222-2222-222222222222")
        Transaction.objects.filter(pk=paid.pk).update(
            created_at=timezone.now() - timedelta(minutes=5)
        )
        Transaction.objects.filter(pk=stale.pk).update(
            created_at=timezone.now() - timedelta(hours=30)
        )

        def status_for(tracking_id):
            if tracking_id == paid.gateway_transaction_id:
                return verified(reference=paid.transaction_id)
            return verified(status="pending", amount="7.00", reference=stale.transaction_id)

        with patch_status(side_effect=status_for):
            summary = pesapal_flow.reconcile_pending()

        assert summary["completed"] == 1 and summary["expired"] == 1
        paid.refresh_from_db()
        stale.refresh_from_db()
        assert paid.status == "completed"
        assert stale.status == "cancelled"
        assert balance(user) == Decimal("50.00")


# ----------------------------------------------------------------------------- payment check command


@pytest.mark.django_db
class TestPesapalCheckCommand:
    def test_passes_when_configured(self, settings):
        ipn_url = "https://biasharabridges.com/payments/webhooks/pesapal/"
        with (
            mock.patch.object(PesapalGateway, "_get_token", return_value="tok"),
            mock.patch.object(
                PesapalGateway,
                "list_ipns",
                return_value=[{"ipn_id": "ipn-123", "url": ipn_url}],
            ),
        ):
            call_command("pesapal_check")

    def test_fails_when_a_legacy_gateway_is_on(self, settings):
        settings.ENABLE_STRIPE = True
        with (
            mock.patch.object(PesapalGateway, "_get_token", return_value="tok"),
            mock.patch.object(PesapalGateway, "list_ipns", return_value=[]),
        ):
            with pytest.raises(CommandError):
                call_command("pesapal_check")
