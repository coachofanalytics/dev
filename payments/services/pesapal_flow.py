"""
Pesapal checkout and payment verification.

Callback safety rules this module enforces:

1. An IPN or a customer redirect is only a *hint* that an order may have
   changed. It carries no payment status, and its contents are never trusted.
2. The hint's OrderTrackingId must match the tracking id Pesapal returned for
   that merchant reference when we created the order.
3. The status always comes from our own authenticated GetTransactionStatus call
   (independent verification), and Pesapal's verified merchant reference,
   amount and currency must all match our Transaction before anything is
   credited.
4. Processing is idempotent: the Transaction row is locked while it changes, and
   a transaction credits the wallet at most once no matter how many IPNs,
   redirects, status polls or reconciliation runs arrive.

Every Pesapal payment is recorded as a wallet top-up ("deposit"). A
subscription bought with Pesapal tops the wallet up by the plan price and is
then paid from the wallet, so the money is only ever counted once.
"""

import logging
import re
from datetime import timedelta
from decimal import Decimal
from typing import Optional

from django.conf import settings
from django.db import transaction as db_transaction
from django.urls import reverse
from django.utils import timezone

from ..models import (
    FraudAlert,
    Invoice,
    SubscriptionPlan,
    Transaction,
    UserSubscription,
    Wallet,
)
from .pesapal_service import PesapalError, PesapalGateway

logger = logging.getLogger("payments.pesapal")

GATEWAY = "pesapal"
MERCHANT_REFERENCE_RE = re.compile(r"^TXN-\d{14}-[0-9A-F]{6}$")
TRACKING_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")

PURPOSE_DEPOSIT = "deposit"
PURPOSE_SUBSCRIPTION = "subscription"
PURPOSE_RENEWAL = "renewal"
SUBSCRIPTION_PURPOSES = (PURPOSE_SUBSCRIPTION, PURPOSE_RENEWAL)


class PesapalNotConfigured(Exception):
    """Pesapal is disabled or missing keys / IPN id / a usable currency."""


# Outcomes of applying a status hint. The IPN view maps these to responses.
OUTCOME_COMPLETED = "completed"
OUTCOME_ALREADY_COMPLETED = "already_completed"
OUTCOME_FAILED = "failed"
OUTCOME_PENDING = "pending"
OUTCOME_REVERSED = "reversed"
OUTCOME_MISMATCH = "verification_mismatch"
OUTCOME_HELD = "held_for_review"
OUTCOME_UNAVAILABLE = "verification_unavailable"
OUTCOME_UNKNOWN = "unknown_reference"
OUTCOME_TRACKING_MISMATCH = "tracking_mismatch"
OUTCOME_INVALID = "invalid_request"

# Outcomes where we did our job (Pesapal should not retry the IPN).
PROCESSED_OUTCOMES = {
    OUTCOME_COMPLETED,
    OUTCOME_ALREADY_COMPLETED,
    OUTCOME_FAILED,
    OUTCOME_PENDING,
    OUTCOME_REVERSED,
    OUTCOME_MISMATCH,
    OUTCOME_HELD,
}


def get_gateway() -> PesapalGateway:
    if not getattr(settings, "ENABLE_PESAPAL", False):
        raise PesapalNotConfigured("Pesapal is disabled")
    gateway = PesapalGateway.from_settings()
    if not gateway.validate_config():
        raise PesapalNotConfigured("Pesapal keys are not configured")
    return gateway


# =============================================================================
# Starting a checkout
# =============================================================================


def _billing_address(user) -> dict:
    profile = getattr(user, "profile", None)
    return {
        "email_address": user.email or "",
        "phone_number": (getattr(profile, "phone", "") or "").strip(),
        "first_name": user.first_name or "",
        "last_name": user.last_name or "",
    }


def start_checkout(
    *,
    user,
    amount: Decimal,
    purpose: str = PURPOSE_DEPOSIT,
    plan: Optional[SubscriptionPlan] = None,
    subscription: Optional[UserSubscription] = None,
) -> Transaction:
    """
    Create a pending Transaction and a matching Pesapal order.

    Returns the Transaction; send the customer to
    ``transaction.metadata["pesapal_redirect_url"]``. Nothing is credited here.
    """
    gateway = get_gateway()
    if not settings.PESAPAL_IPN_ID:
        raise PesapalNotConfigured("PESAPAL_IPN_ID is not configured")

    wallet, _ = Wallet.objects.get_or_create(user=user)
    currency = settings.PESAPAL_CURRENCY
    if currency != wallet.currency:
        # Crediting a wallet in a different currency would need a conversion
        # rate we have not agreed on; refuse rather than credit a wrong amount.
        raise PesapalNotConfigured(
            f"PESAPAL_CURRENCY ({currency}) must match the wallet currency ({wallet.currency})"
        )

    amount = Decimal(amount).quantize(Decimal("0.01"))
    metadata = {"purpose": purpose}
    if purpose == PURPOSE_DEPOSIT:
        description = "Biashara Bridges wallet top-up"
    elif purpose == PURPOSE_SUBSCRIPTION and plan is not None:
        metadata.update({"plan_id": plan.id, "plan_name": plan.name})
        description = f"Biashara Bridges subscription: {plan.name}"
    elif purpose == PURPOSE_RENEWAL and subscription is not None:
        metadata.update(
            {
                "subscription_id": subscription.id,
                "plan_id": subscription.plan_id,
                "plan_name": subscription.plan.name,
            }
        )
        description = f"Biashara Bridges renewal: {subscription.plan.name}"
    else:
        raise ValueError(f"Invalid Pesapal checkout purpose {purpose!r}")

    txn = Transaction.objects.create(
        user=user,
        wallet=wallet,
        transaction_type="deposit",
        amount=amount,
        currency=currency,
        payment_gateway=GATEWAY,
        status="pending",
        metadata=metadata,
    )

    callback_url = settings.SITE_URL.rstrip("/") + reverse("payments:pesapal_return")
    try:
        order = gateway.submit_order(
            merchant_reference=txn.transaction_id,
            amount=amount,
            currency=currency,
            description=description,
            callback_url=callback_url,
            notification_id=settings.PESAPAL_IPN_ID,
            billing_address=_billing_address(user),
        )
    except PesapalError as exc:
        txn.mark_as_failed(reason=f"Could not create Pesapal order: {exc}")
        logger.error("Pesapal order creation failed for %s: %s", txn.transaction_id, exc)
        raise

    txn.gateway_transaction_id = order["order_tracking_id"]
    txn.metadata["pesapal_redirect_url"] = order["redirect_url"]
    txn.metadata["pesapal_environment"] = gateway.environment
    txn.save(update_fields=["gateway_transaction_id", "metadata", "updated_at"])

    _log_activity(
        txn,
        "deposit",
        f"Pesapal checkout started: {currency} {amount} ({purpose})",
        {"gateway": GATEWAY, "amount": str(amount), "purpose": purpose},
    )
    logger.info("Pesapal order %s created for %s", order["order_tracking_id"], txn.transaction_id)
    return txn


# =============================================================================
# Verifying and applying a status
# =============================================================================


def apply_status_hint(*, order_tracking_id: str, merchant_reference: str, source: str) -> str:
    """
    Handle an IPN or customer redirect. Both are untrusted hints: the ids are
    checked against our records and the real status is fetched from Pesapal.
    """
    order_tracking_id = (order_tracking_id or "").strip()
    merchant_reference = (merchant_reference or "").strip()
    if not TRACKING_ID_RE.match(order_tracking_id) or not MERCHANT_REFERENCE_RE.match(
        merchant_reference
    ):
        logger.warning(
            "Pesapal %s: malformed ids tracking=%r reference=%r",
            source,
            order_tracking_id[:80],
            merchant_reference[:80],
        )
        return OUTCOME_INVALID

    txn = Transaction.objects.filter(
        transaction_id=merchant_reference, payment_gateway=GATEWAY
    ).first()
    if txn is None:
        logger.warning("Pesapal %s: unknown merchant reference %s", source, merchant_reference)
        return OUTCOME_UNKNOWN

    if txn.gateway_transaction_id != order_tracking_id:
        logger.warning(
            "Pesapal %s: tracking id %s does not belong to %s (expected %s)",
            source,
            order_tracking_id,
            merchant_reference,
            txn.gateway_transaction_id,
        )
        return OUTCOME_TRACKING_MISMATCH

    return verify_transaction(txn, source=source)


def verify_transaction(txn: Transaction, *, source: str) -> str:
    """Fetch the authoritative status from Pesapal and apply it idempotently."""
    if txn.payment_gateway != GATEWAY or not txn.gateway_transaction_id:
        return OUTCOME_UNKNOWN

    try:
        status = get_gateway().get_transaction_status(txn.gateway_transaction_id)
    except (PesapalError, PesapalNotConfigured) as exc:
        logger.error("Pesapal %s: could not verify %s: %s", source, txn.transaction_id, exc)
        return OUTCOME_UNAVAILABLE

    # Pesapal's own record must be for this exact order.
    if status["merchant_reference"] and status["merchant_reference"] != txn.transaction_id:
        logger.error(
            "Pesapal %s: status for %s names merchant reference %s",
            source,
            txn.transaction_id,
            status["merchant_reference"],
        )
        _flag_for_review(
            txn,
            "Pesapal returned a different merchant reference for this order",
            {"pesapal_merchant_reference": status["merchant_reference"]},
        )
        return OUTCOME_MISMATCH

    outcome = _apply_verified_status(txn.pk, status, source)

    if outcome == OUTCOME_COMPLETED:
        fresh = Transaction.objects.get(pk=txn.pk)
        _after_credit(fresh)
    if outcome in (OUTCOME_COMPLETED, OUTCOME_ALREADY_COMPLETED):
        settle_subscription(txn.pk)
    return outcome


def _apply_verified_status(txn_pk: int, status: dict, source: str) -> str:
    now = timezone.now().isoformat()
    with db_transaction.atomic():
        txn = Transaction.objects.select_for_update().get(pk=txn_pk)
        meta = txn.metadata or {}
        meta["pesapal_last_status"] = status["description"] or status["status"]
        meta["pesapal_last_checked_at"] = now
        meta["pesapal_last_checked_via"] = source

        if meta.get("pesapal_review"):
            txn.metadata = meta
            txn.save(update_fields=["metadata", "updated_at"])
            return OUTCOME_HELD

        verified = status["status"]

        if verified == "completed":
            if txn.status == "completed":
                txn.metadata = meta
                txn.save(update_fields=["metadata", "updated_at"])
                return OUTCOME_ALREADY_COMPLETED
            if txn.status == "refunded":
                txn.metadata = meta
                txn.save(update_fields=["metadata", "updated_at"])
                return OUTCOME_ALREADY_COMPLETED

            amount_ok = status["amount"] is not None and status["amount"] == txn.amount
            currency_ok = status["currency"] == (txn.currency or "").upper()
            if not (amount_ok and currency_ok):
                meta["pesapal_review"] = {
                    "reason": "amount_or_currency_mismatch",
                    "expected": f"{txn.currency} {txn.amount}",
                    "pesapal": f"{status['currency']} {status['amount']}",
                    "flagged_at": now,
                }
                meta["failure_reason"] = (
                    "Pesapal reported a different amount or currency; held for staff review"
                )
                txn.status = "failed"
                txn.metadata = meta
                txn.save(update_fields=["status", "metadata", "updated_at"])
                _create_alert(
                    txn,
                    "amount",
                    "high",
                    f"Pesapal payment {txn.transaction_id} verified as {status['currency']} "
                    f"{status['amount']} but we expected {txn.currency} {txn.amount}. "
                    "Wallet NOT credited; check the Pesapal dashboard.",
                    meta["pesapal_review"],
                )
                return OUTCOME_MISMATCH

            # Pesapal confirms the money arrived. This also recovers a payment
            # completed after our own pending order was cancelled or a first
            # attempt failed (Pesapal lets the customer retry on the same order).
            wallet = Wallet.objects.select_for_update().get(pk=txn.wallet_id)
            wallet.balance += txn.amount
            wallet.save(update_fields=["balance", "updated_at"])

            meta.update(
                {
                    "pesapal_confirmation_code": status["confirmation_code"],
                    "pesapal_payment_method": status["payment_method"],
                    "pesapal_payment_account": status["payment_account"],
                    "completed_at": now,
                    "verified_via": source,
                }
            )
            meta.pop("failure_reason", None)
            txn.status = "completed"
            txn.metadata = meta
            txn.save(update_fields=["status", "metadata", "updated_at"])
            logger.info(
                "Pesapal %s: %s verified and credited %s %s",
                source,
                txn.transaction_id,
                txn.currency,
                txn.amount,
            )
            return OUTCOME_COMPLETED

        if verified == "failed":
            if txn.status == "pending":
                meta["failure_reason"] = status["message"] or "Payment failed at Pesapal"
                meta["failed_at"] = now
                txn.status = "failed"
                txn.metadata = meta
                txn.save(update_fields=["status", "metadata", "updated_at"])
                return OUTCOME_FAILED
            txn.metadata = meta
            txn.save(update_fields=["metadata", "updated_at"])
            return OUTCOME_ALREADY_COMPLETED if txn.status == "completed" else OUTCOME_FAILED

        if verified == "reversed":
            if txn.status == "completed" and not meta.get("pesapal_reversal_flagged_at"):
                meta["pesapal_reversal_flagged_at"] = now
                txn.metadata = meta
                txn.save(update_fields=["metadata", "updated_at"])
                _create_alert(
                    txn,
                    "pattern",
                    "high",
                    f"Pesapal reports payment {txn.transaction_id} ({txn.currency} {txn.amount}) "
                    "was REVERSED after the wallet was credited. Review and adjust manually.",
                    {"pesapal_status": status["description"]},
                )
            elif txn.status == "pending":
                meta["failure_reason"] = "Payment reversed at Pesapal"
                txn.status = "failed"
                txn.metadata = meta
                txn.save(update_fields=["status", "metadata", "updated_at"])
            else:
                txn.metadata = meta
                txn.save(update_fields=["metadata", "updated_at"])
            return OUTCOME_REVERSED

        # Not paid yet.
        txn.metadata = meta
        txn.save(update_fields=["metadata", "updated_at"])
        return OUTCOME_PENDING


def _after_credit(txn: Transaction) -> None:
    _log_activity(
        txn,
        "deposit",
        f"Pesapal payment verified: {txn.currency} {txn.amount}",
        {
            "gateway": GATEWAY,
            "amount": str(txn.amount),
            "status": "completed",
            "confirmation_code": txn.metadata.get("pesapal_confirmation_code", ""),
        },
    )
    try:
        from .. import tasks as payment_tasks

        payment_tasks.send_deposit_confirmation.delay(
            txn.user_id, str(txn.amount), txn.currency, txn.transaction_id
        )
    except Exception as exc:  # email is best effort; the credit already stands
        logger.warning("Could not queue deposit confirmation for %s: %s", txn.transaction_id, exc)


# =============================================================================
# Subscriptions paid through Pesapal
# =============================================================================


def settle_subscription(txn_pk: int) -> Optional[UserSubscription]:
    """
    Pay for the subscription a completed Pesapal top-up was made for, from the
    wallet it credited. Runs at most once per transaction.
    """
    with db_transaction.atomic():
        txn = Transaction.objects.select_for_update().get(pk=txn_pk)
        meta = txn.metadata or {}
        if txn.status != "completed" or meta.get("purpose") not in SUBSCRIPTION_PURPOSES:
            return None
        if meta.get("subscription_settled_at"):
            return None

        now = timezone.now()
        purpose = meta["purpose"]
        renewal = None
        if purpose == PURPOSE_RENEWAL:
            renewal = UserSubscription.objects.filter(
                id=meta.get("subscription_id"), user_id=txn.user_id
            ).first()
            plan = renewal.plan if renewal else None
        else:
            plan = SubscriptionPlan.objects.filter(id=meta.get("plan_id")).first()

        def _leave_in_wallet(reason: str):
            meta["subscription_settled_at"] = now.isoformat()
            meta["subscription_note"] = f"{reason}; the payment stays in the wallet"
            txn.metadata = meta
            txn.save(update_fields=["metadata", "updated_at"])
            logger.warning("Pesapal %s: %s", txn.transaction_id, reason)

        if plan is None:
            _leave_in_wallet("Plan or subscription no longer exists")
            return None

        active = UserSubscription.objects.filter(user_id=txn.user_id, status="active")
        if renewal is not None:
            active = active.exclude(id=renewal.id)
        if active.exists():
            _leave_in_wallet("User already has an active subscription")
            return None

        wallet = Wallet.objects.select_for_update().get(pk=txn.wallet_id)
        if wallet.balance < plan.price:
            _leave_in_wallet(f"Wallet balance below plan price {plan.price}")
            return None
        # Spending limits are not applied: the customer paid Pesapal for this
        # specific purchase moments ago; this debit only books it.
        wallet.balance -= plan.price
        wallet.save(update_fields=["balance", "updated_at"])

        Transaction.objects.create(
            user_id=txn.user_id,
            wallet=wallet,
            transaction_type="subscription_payment",
            amount=plan.price,
            currency=txn.currency,
            payment_gateway="wallet",
            status="completed",
            metadata={
                "plan_id": plan.id,
                "plan_name": plan.name,
                "renewal": renewal is not None,
                "funded_by": txn.transaction_id,
            },
        )

        if renewal is not None:
            subscription = renewal
            subscription.payment_method = GATEWAY
            subscription.activate()
            description = f"Renewal of subscription to {plan.name}"
        else:
            subscription = UserSubscription.objects.create(
                user_id=txn.user_id, plan=plan, payment_method=GATEWAY, status="pending"
            )
            subscription.activate()
            description = f"Subscription to {plan.name}"

        Invoice.objects.create(
            user_id=txn.user_id,
            subscription=subscription,
            amount=plan.price,
            currency=txn.currency,
            status="paid",
            due_date=now,
            paid_date=now,
            description=description,
        )

        meta["subscription_settled_at"] = now.isoformat()
        meta["subscription_id"] = subscription.id
        txn.metadata = meta
        txn.save(update_fields=["metadata", "updated_at"])
        logger.info("Pesapal %s: activated subscription %s", txn.transaction_id, subscription.id)
        return subscription


# =============================================================================
# Reconciliation (covers IPNs that never arrive)
# =============================================================================


def reconcile_pending(min_age_minutes: int = 2) -> dict:
    """
    Re-verify pending Pesapal orders with Pesapal, expire ones that were never
    paid, and finish any subscription settlement that did not complete.
    """
    now = timezone.now()
    summary = {"checked": 0, "completed": 0, "failed": 0, "expired": 0, "settled": 0}

    pending = Transaction.objects.filter(
        payment_gateway=GATEWAY,
        status="pending",
        gateway_transaction_id__isnull=False,
        created_at__lte=now - timedelta(minutes=min_age_minutes),
    ).order_by("created_at")[:200]

    expiry = now - timedelta(hours=settings.PESAPAL_PENDING_EXPIRY_HOURS)
    for txn in pending:
        summary["checked"] += 1
        outcome = verify_transaction(txn, source="reconcile")
        if outcome == OUTCOME_COMPLETED:
            summary["completed"] += 1
        elif outcome == OUTCOME_FAILED:
            summary["failed"] += 1
        elif outcome == OUTCOME_PENDING and txn.created_at < expiry:
            with db_transaction.atomic():
                locked = Transaction.objects.select_for_update().get(pk=txn.pk)
                if locked.status == "pending":
                    locked.status = "cancelled"
                    locked.metadata["cancellation_reason"] = (
                        f"No payment received within {settings.PESAPAL_PENDING_EXPIRY_HOURS}h"
                    )
                    locked.metadata["cancelled_at"] = now.isoformat()
                    locked.save(update_fields=["status", "metadata", "updated_at"])
                    summary["expired"] += 1

    unsettled = Transaction.objects.filter(
        payment_gateway=GATEWAY,
        status="completed",
        created_at__gte=now - timedelta(days=7),
    )
    for txn in unsettled:
        meta = txn.metadata or {}
        if meta.get("purpose") in SUBSCRIPTION_PURPOSES and not meta.get("subscription_settled_at"):
            if settle_subscription(txn.pk):
                summary["settled"] += 1

    return summary


# =============================================================================
# Helpers
# =============================================================================


def _log_activity(txn: Transaction, action_type: str, description: str, metadata: dict) -> None:
    from .security_service import WalletSecurityService

    try:
        WalletSecurityService.log_activity(
            user=txn.user,
            action_type=action_type,
            description=description,
            wallet=txn.wallet,
            metadata={**metadata, "transaction_id": txn.transaction_id},
        )
    except Exception as exc:  # audit logging must never undo a verified payment
        logger.warning("Could not log wallet activity for %s: %s", txn.transaction_id, exc)


def _create_alert(txn: Transaction, alert_type: str, severity: str, description: str, meta: dict):
    # Created directly (not via WalletSecurityService) so staff see it in the
    # fraud-alert queue without the customer being emailed a "suspicious
    # activity" notice for what is usually a provider-side discrepancy.
    FraudAlert.objects.create(
        user=txn.user,
        wallet=txn.wallet,
        transaction=txn,
        alert_type=alert_type,
        severity=severity,
        description=description,
        metadata={"gateway": GATEWAY, "transaction_id": txn.transaction_id, **meta},
    )
    logger.error("Pesapal alert for %s: %s", txn.transaction_id, description)


def _flag_for_review(txn: Transaction, reason: str, extra: dict) -> None:
    with db_transaction.atomic():
        locked = Transaction.objects.select_for_update().get(pk=txn.pk)
        meta = locked.metadata or {}
        if meta.get("pesapal_review"):
            return
        meta["pesapal_review"] = {
            "reason": reason,
            **extra,
            "flagged_at": timezone.now().isoformat(),
        }
        locked.metadata = meta
        locked.save(update_fields=["metadata", "updated_at"])
        _create_alert(locked, "pattern", "high", f"{reason} ({locked.transaction_id})", extra)
