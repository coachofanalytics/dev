"""
Webhook handlers for Stripe, PayPal, and M-Pesa payment gateways.
"""

import hashlib
import hmac
import json
import logging
from decimal import Decimal

import requests
import stripe
from django.conf import settings
from django.db import transaction as db_transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .legacy_gateways import require_gateway
from .models import Transaction, Wallet

logger = logging.getLogger(__name__)


# ============================================================================
# STRIPE WEBHOOK HANDLERS
# ============================================================================


@csrf_exempt
@require_http_methods(["POST"])
@require_gateway("stripe")
def stripe_webhook(request):
    """
    Main Stripe webhook handler.
    Verifies webhook signature and handles payment events.
    """
    payload = request.body
    sig_header = request.META.get("HTTP_STRIPE_SIGNATURE")

    try:
        # Get Stripe secret key from settings
        stripe_webhook_secret = settings.STRIPE_WEBHOOK_SECRET

        # Verify webhook signature
        event = stripe.Webhook.construct_event(payload, sig_header, stripe_webhook_secret)
    except ValueError:
        # Invalid payload
        return JsonResponse({"error": "Invalid payload"}, status=400)
    except stripe.SignatureVerificationError:
        # Invalid signature (updated for newer Stripe SDK)
        return JsonResponse({"error": "Invalid signature"}, status=400)
    except Exception as e:
        # Other errors
        return JsonResponse({"error": str(e)}, status=400)

    try:
        # Handle different event types
        event_type = event["type"]
        data = event["data"]["object"]

        if event_type == "payment_intent.succeeded":
            handle_stripe_payment_success(data)
        elif event_type == "payment_intent.payment_failed":
            handle_stripe_payment_failed(data)
        elif event_type == "charge.refunded":
            handle_stripe_refund(data)

        return JsonResponse({"status": "received"}, status=200)

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def handle_stripe_payment_success(payment_intent):
    """
    Handle successful Stripe payment.
    Updates transaction to completed and credits wallet.
    Uses atomic transactions and idempotency checks.
    """
    try:
        gateway_transaction_id = payment_intent.get("id")
        payment_intent.get("metadata", {})

        # Use atomic transaction with row locking
        with db_transaction.atomic():
            # Find and lock transaction by gateway ID
            transaction = Transaction.objects.select_for_update().get(
                gateway_transaction_id=gateway_transaction_id, payment_gateway="stripe"
            )

            # IDEMPOTENCY CHECK: Skip if already processed
            if transaction.status == "completed":
                logger.info(
                    f"Stripe webhook: Transaction {gateway_transaction_id} already completed, skipping"
                )
                return

            # Update transaction status
            transaction.status = "completed"
            transaction.metadata["stripe_event"] = "payment_intent.succeeded"
            transaction.metadata["charged_at"] = timezone.now().isoformat()
            transaction.save()

            # Credit user's wallet with row locking
            wallet = transaction.wallet
            if wallet:
                locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                locked_wallet.balance += transaction.amount
                locked_wallet.save()
                logger.info(
                    f"Stripe webhook: Credited wallet {locked_wallet.id} with {transaction.amount}"
                )

            # Mark subscription as active if linked
            if transaction.invoice:
                transaction.invoice.mark_as_paid()

            # Check if this payment is for a subscription purchase
            if transaction.transaction_type == "deposit":
                subscription_plan_id = transaction.metadata.get("subscription_plan_id")
                subscription_renewal_id = transaction.metadata.get("subscription_renewal_id")

                if subscription_plan_id:
                    # Create new subscription
                    from .models import SubscriptionPlan, UserSubscription

                    try:
                        plan = SubscriptionPlan.objects.get(id=subscription_plan_id, is_active=True)
                        subscription = UserSubscription.objects.create(
                            user=transaction.user,
                            plan=plan,
                            payment_method=transaction.payment_gateway,
                            status="pending",
                        )
                        subscription.activate()
                    except SubscriptionPlan.DoesNotExist:
                        pass
                elif subscription_renewal_id:
                    # Renew existing subscription
                    from .models import UserSubscription

                    try:
                        subscription = UserSubscription.objects.get(
                            id=subscription_renewal_id, user=transaction.user
                        )
                        subscription.status = "active"
                        subscription.activate()
                    except UserSubscription.DoesNotExist:
                        pass

    except Transaction.DoesNotExist:
        logger.warning(f"Stripe webhook: Transaction not found for {payment_intent.get('id')}")
    except Exception as e:
        logger.error(f"Stripe webhook error: {str(e)}")


def handle_stripe_payment_failed(payment_intent):
    """
    Handle failed Stripe payment.
    Updates transaction to failed status.
    """
    try:
        gateway_transaction_id = payment_intent.get("id")
        last_payment_error = payment_intent.get("last_payment_error", {})
        error_message = last_payment_error.get("message", "Unknown error")

        # Find transaction by gateway ID
        transaction = Transaction.objects.get(
            gateway_transaction_id=gateway_transaction_id, payment_gateway="stripe"
        )

        # Update transaction status
        transaction.mark_as_failed(reason=error_message)
        transaction.metadata["stripe_error"] = error_message
        transaction.metadata["failed_at"] = timezone.now().isoformat()
        transaction.save()

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass


def handle_stripe_refund(charge):
    """
    Handle Stripe refund.
    Creates refund transaction and credits wallet.
    Uses atomic transaction with row locking for race condition safety.
    """
    try:
        gateway_transaction_id = charge.get("id")
        refund_amount = Decimal(str(charge.get("amount_refunded", 0))) / 100  # Convert from cents

        # Find original transaction
        original_transaction = Transaction.objects.get(
            gateway_transaction_id=gateway_transaction_id, payment_gateway="stripe"
        )

        # Use atomic transaction for data integrity
        with db_transaction.atomic():
            # Create refund transaction
            refund_transaction = Transaction.objects.create(
                user=original_transaction.user,
                wallet=original_transaction.wallet,
                invoice=original_transaction.invoice,
                transaction_type="refund",
                amount=refund_amount,
                currency=original_transaction.currency,
                payment_gateway="stripe",
                gateway_transaction_id=f"{gateway_transaction_id}_refund",
                status="completed",
                metadata={
                    "original_transaction_id": original_transaction.transaction_id,
                    "original_charge_id": gateway_transaction_id,
                    "refunded_at": timezone.now().isoformat(),
                },
            )

            # Update original transaction
            original_transaction.status = "refunded"
            original_transaction.metadata["refund_id"] = refund_transaction.transaction_id
            original_transaction.save()

            # Credit wallet with row locking (handled inside credit method)
            wallet = original_transaction.wallet
            if wallet:
                wallet.credit(refund_amount)

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass


# ============================================================================
# PAYPAL WEBHOOK HANDLERS
# ============================================================================


@csrf_exempt
@require_http_methods(["POST"])
@require_gateway("paypal")
def paypal_webhook(request):
    """
    PayPal IPN (Instant Payment Notification) handler.
    Verifies IPN with PayPal and processes payment notifications.
    """
    try:
        # Get the IPN data
        ipn_data = request.POST.dict()

        # Verify IPN with PayPal
        if not verify_paypal_ipn(ipn_data):
            return JsonResponse({"error": "IPN verification failed"}, status=400)

        # Get payment status
        payment_status = ipn_data.get("payment_status")

        if payment_status == "Completed":
            handle_paypal_payment_success(ipn_data)
        elif payment_status == "Refunded":
            handle_paypal_refund(ipn_data)
        elif payment_status == "Failed":
            handle_paypal_payment_failed(ipn_data)

        return JsonResponse({"status": "received"}, status=200)

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def verify_paypal_ipn(ipn_data):
    """
    Verify PayPal IPN signature.
    """
    try:
        paypal_url = settings.PAYPAL_IPN_URL  # Set to sandbox or live URL in settings

        # Prepare verification data
        verify_data = {"cmd": "_notify-validate"}
        verify_data.update(ipn_data)

        # Send verification request to PayPal
        response = requests.post(paypal_url, data=verify_data, timeout=10)

        return response.text == "VERIFIED"

    except Exception:
        return False


def handle_paypal_payment_success(ipn_data):
    """
    Handle successful PayPal payment.
    Updates transaction to completed and credits wallet.
    Uses atomic transactions and idempotency checks.
    """
    try:
        gateway_transaction_id = ipn_data.get("txn_id")
        ipn_data.get("custom", "")
        Decimal(ipn_data.get("mc_gross", 0))

        # Use atomic transaction with row locking
        with db_transaction.atomic():
            # Find and lock transaction by gateway ID
            transaction = Transaction.objects.select_for_update().get(
                gateway_transaction_id=gateway_transaction_id, payment_gateway="paypal"
            )

            # IDEMPOTENCY CHECK: Skip if already processed
            if transaction.status == "completed":
                logger.info(
                    f"PayPal webhook: Transaction {gateway_transaction_id} already completed, skipping"
                )
                return

            # Update transaction status
            transaction.status = "completed"
            transaction.metadata["paypal_event"] = "payment_status_completed"
            transaction.metadata["paypal_payer_email"] = ipn_data.get("payer_email", "")
            transaction.metadata["paid_at"] = timezone.now().isoformat()
            transaction.save()

            # Credit wallet with row locking
            wallet = transaction.wallet
            if wallet:
                locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                locked_wallet.balance += transaction.amount
                locked_wallet.save()
                logger.info(
                    f"PayPal webhook: Credited wallet {locked_wallet.id} with {transaction.amount}"
                )

            # Mark invoice as paid if linked
            if transaction.invoice:
                transaction.invoice.mark_as_paid()

    except Transaction.DoesNotExist:
        logger.warning(f"PayPal webhook: Transaction not found for {ipn_data.get('txn_id')}")
    except Exception as e:
        logger.error(f"PayPal webhook error: {str(e)}")


def handle_paypal_payment_failed(ipn_data):
    """
    Handle failed PayPal payment.
    Updates transaction to failed status.
    """
    try:
        gateway_transaction_id = ipn_data.get("txn_id")
        reason = ipn_data.get("reason_code", "Unknown reason")

        # Find transaction by gateway ID
        transaction = Transaction.objects.get(
            gateway_transaction_id=gateway_transaction_id, payment_gateway="paypal"
        )

        # Update transaction status
        transaction.mark_as_failed(reason=reason)
        transaction.metadata["paypal_error"] = reason
        transaction.metadata["failed_at"] = timezone.now().isoformat()
        transaction.save()

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass


def handle_paypal_refund(ipn_data):
    """
    Handle PayPal refund.
    Creates refund transaction and credits wallet.
    Uses atomic transaction with row locking for race condition safety.
    """
    try:
        gateway_transaction_id = ipn_data.get("txn_id")
        parent_txn_id = ipn_data.get("parent_txn_id")
        refund_amount = Decimal(ipn_data.get("mc_gross", 0))

        # Find original transaction
        original_transaction = Transaction.objects.get(
            gateway_transaction_id=parent_txn_id, payment_gateway="paypal"
        )

        # Use atomic transaction for data integrity
        with db_transaction.atomic():
            # Create refund transaction
            refund_transaction = Transaction.objects.create(
                user=original_transaction.user,
                wallet=original_transaction.wallet,
                invoice=original_transaction.invoice,
                transaction_type="refund",
                amount=abs(refund_amount),
                currency=original_transaction.currency,
                payment_gateway="paypal",
                gateway_transaction_id=f"{parent_txn_id}_refund",
                status="completed",
                metadata={
                    "original_transaction_id": original_transaction.transaction_id,
                    "original_txn_id": parent_txn_id,
                    "refund_txn_id": gateway_transaction_id,
                    "refunded_at": timezone.now().isoformat(),
                },
            )

            # Update original transaction
            original_transaction.status = "refunded"
            original_transaction.metadata["refund_id"] = refund_transaction.transaction_id
            original_transaction.save()

            # Credit wallet with row locking (handled inside credit method)
            wallet = original_transaction.wallet
            if wallet:
                wallet.credit(abs(refund_amount))

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass


# ============================================================================
# M-PESA WEBHOOK HANDLERS
# ============================================================================


def verify_mpesa_signature(request):
    """
    Verify M-Pesa callback signature.
    Safaricom signs callbacks using HMAC-SHA256 with the passkey.
    """
    try:
        signature = request.headers.get("X-Mpesa-Signature", "")
        if not signature:
            # Some M-Pesa implementations use a different header
            signature = request.headers.get("Authorization", "").replace("Bearer ", "")

        if not signature:
            logger.warning("M-Pesa webhook: No signature provided")
            return False

        # Get the passkey from settings
        passkey = getattr(settings, "MPESA_PASSKEY", "")
        if not passkey:
            logger.error("M-Pesa webhook: MPESA_PASSKEY not configured")
            return False

        # Create expected signature
        payload = request.body
        expected_signature = hmac.new(passkey.encode("utf-8"), payload, hashlib.sha256).hexdigest()

        # Use constant-time comparison to prevent timing attacks
        return hmac.compare_digest(signature.lower(), expected_signature.lower())
    except Exception as e:
        logger.error(f"M-Pesa signature verification error: {str(e)}")
        return False


@csrf_exempt
@require_http_methods(["POST"])
@require_gateway("mpesa")
def mpesa_webhook(request):
    """
    M-Pesa callback handler for STK push responses.
    Processes payment confirmations from M-Pesa.
    Verifies webhook signature before processing.
    """
    try:
        # Verify webhook signature first
        if not verify_mpesa_signature(request):
            logger.warning("M-Pesa webhook: Invalid signature")
            return JsonResponse({"error": "Invalid signature"}, status=401)

        # Parse JSON callback data
        callback_data = json.loads(request.body)
        body = callback_data.get("Body", {})
        stk_callback = body.get("stkCallback", {})

        # Extract callback details
        result_code = stk_callback.get("ResultCode")
        result_desc = stk_callback.get("ResultDesc")
        stk_callback.get("MerchantRequestID")
        checkout_request_id = stk_callback.get("CheckoutRequestID")

        # Handle result
        if result_code == 0:
            # Success
            callback_metadata = stk_callback.get("CallbackMetadata", {})
            items = callback_metadata.get("Item", [])

            # Extract payment details
            amount = None
            mpesa_receipt_number = None
            phone_number = None

            for item in items:
                item_name = item.get("Name")
                item_value = item.get("Value")

                if item_name == "Amount":
                    amount = Decimal(str(item_value))
                elif item_name == "MpesaReceiptNumber":
                    mpesa_receipt_number = item_value
                elif item_name == "PhoneNumber":
                    phone_number = item_value

            handle_mpesa_payment_success(
                checkout_request_id, amount, mpesa_receipt_number, phone_number
            )
        else:
            # Failed or cancelled
            handle_mpesa_payment_failed(checkout_request_id, result_code, result_desc)

        return JsonResponse({"ResultCode": 0}, status=200)

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def handle_mpesa_payment_success(checkout_request_id, amount, mpesa_receipt_number, phone_number):
    """
    Handle successful M-Pesa payment.
    Updates transaction to completed and credits wallet.
    Uses atomic transactions and idempotency checks.
    """
    try:
        # Use atomic transaction with row locking
        with db_transaction.atomic():
            # Find and lock transaction by checkout request ID
            transaction = Transaction.objects.select_for_update().get(
                gateway_transaction_id=checkout_request_id, payment_gateway="mpesa"
            )

            # IDEMPOTENCY CHECK: Skip if already processed
            if transaction.status == "completed":
                logger.info(
                    f"M-Pesa webhook: Transaction {checkout_request_id} already completed, skipping"
                )
                return

            # Update transaction status
            transaction.status = "completed"
            transaction.metadata["mpesa_receipt_number"] = mpesa_receipt_number
            transaction.metadata["mpesa_phone_number"] = phone_number
            transaction.metadata["mpesa_amount"] = str(amount)
            transaction.metadata["completed_at"] = timezone.now().isoformat()
            transaction.save()

            # Credit wallet with row locking
            wallet = transaction.wallet
            if wallet:
                locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                locked_wallet.balance += transaction.amount
                locked_wallet.save()
                logger.info(
                    f"M-Pesa webhook: Credited wallet {locked_wallet.id} with {transaction.amount}"
                )

            # Mark invoice as paid if linked
            if transaction.invoice:
                transaction.invoice.mark_as_paid()

    except Transaction.DoesNotExist:
        logger.warning(f"M-Pesa webhook: Transaction not found for {checkout_request_id}")
    except Exception as e:
        logger.error(f"M-Pesa webhook error: {str(e)}")


def handle_mpesa_payment_failed(checkout_request_id, result_code, result_desc):
    """
    Handle failed M-Pesa payment.
    Updates transaction to failed status.
    """
    try:
        # Find transaction by checkout request ID
        transaction = Transaction.objects.get(
            gateway_transaction_id=checkout_request_id, payment_gateway="mpesa"
        )

        # Map M-Pesa result codes to user-friendly messages
        error_messages = {
            1: "User cancelled the operation",
            2: "The initiator information is invalid",
            9: "Transaction processing in progress",
        }

        error_reason = error_messages.get(result_code, result_desc)

        # Update transaction status
        transaction.mark_as_failed(reason=error_reason)
        transaction.metadata["mpesa_result_code"] = result_code
        transaction.metadata["mpesa_result_desc"] = result_desc
        transaction.metadata["failed_at"] = timezone.now().isoformat()
        transaction.save()

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass


# ============================================================================
# CASHAPP (SQUARE) WEBHOOK
# ============================================================================


def verify_square_signature(request):
    """
    Verify Square webhook signature using HMAC-SHA256.
    Square sends signature in 'x-square-hmacsha256-signature' header.
    """
    try:
        import base64

        # Get signature from header
        signature = request.headers.get("X-Square-Hmacsha256-Signature", "")
        if not signature:
            logger.warning("CashApp webhook: No signature provided")
            return False

        # Get webhook signature key from settings
        signature_key = getattr(settings, "SQUARE_WEBHOOK_SIGNATURE_KEY", "")
        if not signature_key:
            logger.error("CashApp webhook: SQUARE_WEBHOOK_SIGNATURE_KEY not configured")
            return False

        # Get the notification URL (Square requires this in signature)
        notification_url = getattr(settings, "SQUARE_WEBHOOK_URL", "")
        if not notification_url:
            # Fallback to building from request
            notification_url = request.build_absolute_uri()

        # Create the string to sign: URL + body
        payload = request.body.decode("utf-8")
        string_to_sign = notification_url + payload

        # Calculate expected signature
        expected_signature = base64.b64encode(
            hmac.new(
                signature_key.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
            ).digest()
        ).decode("utf-8")

        # Use constant-time comparison to prevent timing attacks
        return hmac.compare_digest(signature, expected_signature)
    except Exception as e:
        logger.error(f"Square signature verification error: {str(e)}")
        return False


@csrf_exempt
@require_http_methods(["POST"])
@require_gateway("cashapp")
def cashapp_webhook(request):
    """
    Handle CashApp (Square) webhook notifications.
    Square sends webhook events for payment updates.
    Verifies webhook signature before processing.
    """
    try:
        # Verify webhook signature first
        if not verify_square_signature(request):
            logger.warning("CashApp webhook: Invalid signature")
            return JsonResponse({"error": "Invalid signature"}, status=401)

        payload = json.loads(request.body.decode("utf-8"))
        event_type = payload.get("type")

        # Handle different event types
        if event_type == "payment.created":
            handle_cashapp_payment_created(payload.get("data", {}).get("object", {}))
        elif event_type == "payment.updated":
            handle_cashapp_payment_updated(payload.get("data", {}).get("object", {}))
        elif event_type == "refund.created":
            handle_cashapp_refund_created(payload.get("data", {}).get("object", {}))

        return JsonResponse({"status": "success"})

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def handle_cashapp_payment_created(payment_data):
    """Handle CashApp payment created event"""
    try:
        payment_id = payment_data.get("id")
        payment_data.get("status")

        # Find transaction by gateway transaction ID
        transaction = Transaction.objects.get(
            gateway_transaction_id=payment_id, payment_gateway="cashapp"
        )

        transaction.metadata["payment_data"] = payment_data
        transaction.metadata["webhook_received_at"] = timezone.now().isoformat()
        transaction.save()

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass


def handle_cashapp_payment_updated(payment_data):
    """Handle CashApp payment status update with idempotency and atomic transactions"""
    try:
        payment_id = payment_data.get("id")
        status = payment_data.get("status")

        # Use atomic transaction with row locking
        with db_transaction.atomic():
            transaction = Transaction.objects.select_for_update().get(
                gateway_transaction_id=payment_id, payment_gateway="cashapp"
            )

            if status in ["COMPLETED", "APPROVED"]:
                # IDEMPOTENCY CHECK: Skip if already processed
                if transaction.status == "completed":
                    logger.info(
                        f"CashApp webhook: Transaction {payment_id} already completed, skipping"
                    )
                    return

                transaction.mark_as_completed()
                transaction.metadata["completed_at"] = timezone.now().isoformat()
                transaction.save()

                # Credit wallet with row locking
                wallet = transaction.wallet
                if wallet:
                    locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                    locked_wallet.balance += transaction.amount
                    locked_wallet.save()
                    logger.info(
                        f"CashApp webhook: Credited wallet {locked_wallet.id} with {transaction.amount}"
                    )

                # Mark invoice as paid if linked
                if transaction.invoice:
                    transaction.invoice.mark_as_paid()

            elif status in ["CANCELED", "FAILED"]:
                if transaction.status == "failed":
                    return
                transaction.mark_as_failed(reason=f"Payment {status.lower()}")
                transaction.metadata["failed_at"] = timezone.now().isoformat()
                transaction.save()

    except Transaction.DoesNotExist:
        logger.warning(f"CashApp webhook: Transaction not found for {payment_data.get('id')}")
    except Exception as e:
        logger.error(f"CashApp webhook error: {str(e)}")


def handle_cashapp_refund_created(refund_data):
    """Handle CashApp refund created event"""
    try:
        payment_id = refund_data.get("payment_id")
        refund_id = refund_data.get("id")

        transaction = Transaction.objects.get(
            gateway_transaction_id=payment_id, payment_gateway="cashapp"
        )

        # Create refund transaction
        Transaction.objects.create(
            user=transaction.user,
            wallet=transaction.wallet,
            amount=transaction.amount,
            transaction_type="refund",
            payment_gateway="cashapp",
            status="completed",
            gateway_transaction_id=refund_id,
            metadata={"original_transaction_id": transaction.id},
        )

        # Debit wallet
        if transaction.wallet:
            transaction.wallet.debit(transaction.amount)

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass


# ============================================================================
# VENMO (BRAINTREE) WEBHOOK
# ============================================================================


def verify_braintree_signature(request):
    """
    Verify Braintree webhook signature.
    Braintree uses its own signature verification via the SDK.
    """
    try:
        # Braintree webhooks send bt_signature and bt_payload as POST params
        bt_signature = request.POST.get("bt_signature", "")
        bt_payload = request.POST.get("bt_payload", "")

        if not bt_signature or not bt_payload:
            # Try JSON body format
            try:
                body = json.loads(request.body.decode("utf-8"))
                bt_signature = body.get("bt_signature", "")
                bt_payload = body.get("bt_payload", "")
            except json.JSONDecodeError:
                pass

        if not bt_signature or not bt_payload:
            logger.warning("Venmo webhook: No signature or payload provided")
            return False, None

        # Get Braintree gateway configuration
        import braintree

        gateway = braintree.BraintreeGateway(
            braintree.Configuration(
                environment=(
                    braintree.Environment.Sandbox
                    if settings.DEBUG
                    else braintree.Environment.Production
                ),
                merchant_id=getattr(settings, "BRAINTREE_MERCHANT_ID", ""),
                public_key=getattr(settings, "BRAINTREE_PUBLIC_KEY", ""),
                private_key=getattr(settings, "BRAINTREE_PRIVATE_KEY", ""),
            )
        )

        # Verify and parse the webhook notification
        notification = gateway.webhook_notification.parse(bt_signature, bt_payload)
        return True, notification

    except braintree.exceptions.InvalidSignatureError:
        logger.warning("Venmo webhook: Invalid Braintree signature")
        return False, None
    except Exception as e:
        logger.error(f"Braintree signature verification error: {str(e)}")
        return False, None


@csrf_exempt
@require_http_methods(["POST"])
@require_gateway("venmo")
def venmo_webhook(request):
    """
    Handle Venmo (Braintree) webhook notifications.
    Braintree sends webhook events for transaction updates.
    Verifies webhook signature before processing.
    """
    try:
        # Verify webhook signature first
        is_valid, notification = verify_braintree_signature(request)
        if not is_valid:
            logger.warning("Venmo webhook: Invalid signature")
            return JsonResponse({"error": "Invalid signature"}, status=401)

        # If we have a verified notification from Braintree SDK
        if notification:
            notification_type = notification.kind
            if hasattr(notification, "transaction"):
                transaction_data = {
                    "id": notification.transaction.id,
                    "status": notification.transaction.status,
                    "processor_response_text": getattr(
                        notification.transaction, "processor_response_text", ""
                    ),
                }
                transaction_id = notification.transaction.id

                if notification_type == "transaction_settled":
                    handle_venmo_transaction_settled(transaction_id, transaction_data)
                elif notification_type == "transaction_settlement_declined":
                    handle_venmo_transaction_declined(transaction_id, transaction_data)

            return JsonResponse({"status": "success"})

        # Fallback to JSON payload handling (for testing/legacy)
        payload = json.loads(request.body.decode("utf-8"))
        notification_type = payload.get("kind")
        transaction_id = payload.get("transaction", {}).get("id")

        if notification_type == "transaction_settled":
            handle_venmo_transaction_settled(transaction_id, payload.get("transaction", {}))
        elif notification_type == "transaction_settlement_declined":
            handle_venmo_transaction_declined(transaction_id, payload.get("transaction", {}))

        return JsonResponse({"status": "success"})

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def handle_venmo_transaction_settled(transaction_id, transaction_data):
    """Handle Venmo transaction settled event with idempotency and atomic transactions"""
    try:
        # Use atomic transaction with row locking
        with db_transaction.atomic():
            transaction = Transaction.objects.select_for_update().get(
                gateway_transaction_id=transaction_id, payment_gateway="venmo"
            )

            # IDEMPOTENCY CHECK: Skip if already processed
            if transaction.status == "completed":
                logger.info(
                    f"Venmo webhook: Transaction {transaction_id} already completed, skipping"
                )
                return

            transaction.mark_as_completed()
            transaction.metadata["transaction_data"] = transaction_data
            transaction.metadata["settled_at"] = timezone.now().isoformat()
            transaction.save()

            # Credit wallet with row locking
            wallet = transaction.wallet
            if wallet:
                locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                locked_wallet.balance += transaction.amount
                locked_wallet.save()
                logger.info(
                    f"Venmo webhook: Credited wallet {locked_wallet.id} with {transaction.amount}"
                )

            # Mark invoice as paid if linked
            if transaction.invoice:
                transaction.invoice.mark_as_paid()

    except Transaction.DoesNotExist:
        logger.warning(f"Venmo webhook: Transaction not found for {transaction_id}")
    except Exception as e:
        logger.error(f"Venmo webhook error: {str(e)}")


def handle_venmo_transaction_declined(transaction_id, transaction_data):
    """Handle Venmo transaction declined event"""
    try:
        transaction = Transaction.objects.get(
            gateway_transaction_id=transaction_id, payment_gateway="venmo"
        )

        reason = transaction_data.get("processor_response_text", "Transaction declined")
        transaction.mark_as_failed(reason=reason)
        transaction.metadata["declined_at"] = timezone.now().isoformat()
        transaction.metadata["decline_reason"] = reason
        transaction.save()

    except Transaction.DoesNotExist:
        pass
    except Exception:
        pass
