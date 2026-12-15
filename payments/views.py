import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from django_ratelimit.decorators import ratelimit

from accounts.permissions import consumer_required, user_is_executive, user_is_staff_member
from accounts.shared_email import account_type_name
from kyc.decorators import kyc_required
from marketplace.forms import check_upload
from marketplace.permissions import is_business_account

from . import tasks as payment_tasks
from .forms import DepositForm, MPesaDepositForm, StripePaymentMethodForm
from .legacy_gateways import enabled_gateways, require_gateway
from .models import Invoice, SubscriptionPlan, Transaction, UserSubscription, Wallet
from .pesapal_views import begin_checkout
from .services import PaymentGatewayFactory
from .services.pesapal_flow import PURPOSE_DEPOSIT, PURPOSE_RENEWAL, PURPOSE_SUBSCRIPTION

logger = logging.getLogger(__name__)


def get_client_ip(request):
    """Extract client IP address from request for activity logging."""
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


def get_user_agent(request):
    """Extract user agent from request for activity logging."""
    return request.META.get("HTTP_USER_AGENT", "")[:500]


@login_required
@consumer_required
def wallet_dashboard(request):
    from django.utils import timezone

    from .services import CurrencyConversionService

    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    recent_transactions = Transaction.objects.filter(wallet=wallet).order_by("-created_at")

    total_deposited = Transaction.objects.filter(
        wallet=wallet, transaction_type="deposit", status="completed"
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    total_spent = Transaction.objects.filter(wallet=wallet, status="completed").money_out().total()

    # Get user's preferred currency view (default: USD)
    selected_currency = request.session.get("currency_view", "USD")

    # Fetch current exchange rates
    usd_to_kes_rate = CurrencyConversionService.get_exchange_rate("USD", "KES") or Decimal("150.00")
    kes_to_usd_rate = CurrencyConversionService.get_exchange_rate("KES", "USD") or Decimal("0.0067")

    # Calculate balances in both currencies
    if wallet.currency == "USD":
        balance_in_usd = wallet.balance
        balance_in_kes = (wallet.balance * usd_to_kes_rate).quantize(Decimal("0.01"))
    else:  # wallet.currency == 'KES'
        balance_in_kes = wallet.balance
        balance_in_usd = (wallet.balance * kes_to_usd_rate).quantize(Decimal("0.01"))

    # Convert totals to selected currency
    if wallet.currency == "USD":
        if selected_currency == "KES":
            total_deposited_display = (total_deposited * usd_to_kes_rate).quantize(Decimal("0.01"))
            total_spent_display = (total_spent * usd_to_kes_rate).quantize(Decimal("0.01"))
        else:
            total_deposited_display = total_deposited
            total_spent_display = total_spent
    else:  # wallet.currency == 'KES'
        if selected_currency == "USD":
            total_deposited_display = (total_deposited * kes_to_usd_rate).quantize(Decimal("0.01"))
            total_spent_display = (total_spent * kes_to_usd_rate).quantize(Decimal("0.01"))
        else:
            total_deposited_display = total_deposited
            total_spent_display = total_spent

    context = {
        "wallet": wallet,
        "recent_transactions": recent_transactions,
        "pending_pesapal": recent_transactions.filter(payment_gateway="pesapal", status="pending")[
            :3
        ],
        "total_deposited": total_deposited_display,
        "total_spent": total_spent_display,
        "selected_currency": selected_currency,
        "balance_in_usd": balance_in_usd,
        "balance_in_kes": balance_in_kes,
        "usd_to_kes_rate": usd_to_kes_rate,
        "kes_to_usd_rate": kes_to_usd_rate,
        "rate_updated_at": timezone.now(),
    }

    return render(request, "payments/wallet_dashboard.html", context)


@login_required
@require_http_methods(["POST"])
def toggle_currency_view(request):
    """Toggle user's currency view preference (USD/KES)"""
    import json

    from .services import CurrencyConversionService

    try:
        # Parse JSON body
        data = json.loads(request.body)
        currency = data.get("currency", "USD")
    except (json.JSONDecodeError, KeyError):
        # Fallback to POST data
        currency = request.POST.get("currency", "USD")

    if currency not in ["USD", "KES"]:
        return JsonResponse({"success": False, "error": "Invalid currency"}, status=400)

    # Update session
    request.session["currency_view"] = currency

    # Get user's wallet
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    # Get totals
    total_deposited = Transaction.objects.filter(
        wallet=wallet, transaction_type="deposit", status="completed"
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

    total_spent = Transaction.objects.filter(wallet=wallet, status="completed").money_out().total()

    # Fetch current exchange rates
    usd_to_kes_rate = CurrencyConversionService.get_exchange_rate("USD", "KES") or Decimal("150.00")
    kes_to_usd_rate = CurrencyConversionService.get_exchange_rate("KES", "USD") or Decimal("0.0067")

    # Calculate balances in both currencies
    if wallet.currency == "USD":
        balance_in_usd = wallet.balance
        balance_in_kes = (wallet.balance * usd_to_kes_rate).quantize(Decimal("0.01"))
    else:  # wallet.currency == 'KES'
        balance_in_kes = wallet.balance
        balance_in_usd = (wallet.balance * kes_to_usd_rate).quantize(Decimal("0.01"))

    # Convert totals to selected currency
    if wallet.currency == "USD":
        if currency == "KES":
            total_deposited_display = (total_deposited * usd_to_kes_rate).quantize(Decimal("0.01"))
            total_spent_display = (total_spent * usd_to_kes_rate).quantize(Decimal("0.01"))
        else:
            total_deposited_display = total_deposited
            total_spent_display = total_spent
    else:  # wallet.currency == 'KES'
        if currency == "USD":
            total_deposited_display = (total_deposited * kes_to_usd_rate).quantize(Decimal("0.01"))
            total_spent_display = (total_spent * kes_to_usd_rate).quantize(Decimal("0.01"))
        else:
            total_deposited_display = total_deposited
            total_spent_display = total_spent

    return JsonResponse(
        {
            "success": True,
            "currency": currency,
            "selected_currency": currency,
            "message": f"Currency view changed to {currency}",
            "balance_in_usd": str(balance_in_usd),
            "balance_in_kes": str(balance_in_kes),
            "total_deposited": str(total_deposited_display),
            "total_spent": str(total_spent_display),
            "usd_to_kes_rate": str(usd_to_kes_rate),
            "kes_to_usd_rate": str(kes_to_usd_rate),
        }
    )


def filter_transactions(transactions, params):
    """Apply the filters of the Transaction History page. Values that make no sense are ignored."""
    from decimal import InvalidOperation

    from django.utils.dateparse import parse_date

    def date(name):
        try:
            return parse_date(params.get(name, ""))
        except ValueError:
            return None

    def amount(name):
        try:
            value = Decimal(params.get(name, ""))
        except InvalidOperation:
            return None
        return value if value.is_finite() else None

    if params.get("type") in dict(Transaction.TRANSACTION_TYPE_CHOICES):
        transactions = transactions.filter(transaction_type=params["type"])
    if params.get("status") in dict(Transaction.STATUS_CHOICES):
        transactions = transactions.filter(status=params["status"])
    if params.get("gateway") in dict(Transaction.GATEWAY_CHOICES):
        transactions = transactions.filter(payment_gateway=params["gateway"])
    if date("date_from"):
        transactions = transactions.filter(created_at__date__gte=date("date_from"))
    if date("date_to"):
        transactions = transactions.filter(created_at__date__lte=date("date_to"))
    if amount("amount_min") is not None:
        transactions = transactions.filter(amount__gte=amount("amount_min"))
    if amount("amount_max") is not None:
        transactions = transactions.filter(amount__lte=amount("amount_max"))
    search = params.get("search", "").replace("\x00", "").strip()
    if search:
        transactions = transactions.filter(
            Q(transaction_id__icontains=search)
            | Q(gateway_transaction_id__icontains=search)
            | Q(metadata__plan_name__icontains=search)
            | Q(metadata__recipient_email__icontains=search)
            | Q(metadata__sender_email__icontains=search)
        )
    return transactions


@login_required
@consumer_required
def transaction_history(request):
    from django.core.paginator import Paginator

    wallet, _ = Wallet.objects.get_or_create(user=request.user)
    everything = Transaction.objects.filter(wallet=wallet)
    completed = everything.filter(status="completed")

    page_obj = Paginator(
        filter_transactions(everything, request.GET).order_by("-created_at"), 25
    ).get_page(request.GET.get("page"))
    other_filters = request.GET.copy()
    other_filters.pop("page", None)

    context = {
        "wallet": wallet,
        "transactions": page_obj,
        "page_obj": page_obj,
        "other_filters": other_filters.urlencode(),
        "is_filtered": any(value for key, value in request.GET.items() if key != "page"),
        "has_transactions": everything.exists(),
        "total_count": everything.count(),
        "total_deposits": completed.filter(transaction_type="deposit").total(),
        "total_spent": completed.money_out().total(),
        "type_choices": Transaction.TRANSACTION_TYPE_CHOICES,
        "status_choices": Transaction.STATUS_CHOICES,
    }
    return render(request, "payments/transaction_history.html", context)


@login_required
@require_POST
def cancel_transaction(request, transaction_id):
    """Cancel a pending transaction."""
    try:
        transaction = Transaction.objects.get(transaction_id=transaction_id, user=request.user)

        if not transaction.can_be_cancelled:
            messages.error(
                request,
                "This transaction cannot be cancelled. Only pending transactions can be cancelled.",
            )
            return redirect("payments:transaction_history")

        # Cancel the transaction
        reason = request.POST.get("reason", "Cancelled by user")
        transaction.mark_as_cancelled(reason=reason)

        messages.success(request, f"Transaction {transaction_id} has been cancelled successfully.")

    except Transaction.DoesNotExist:
        messages.error(request, "Transaction not found.")

    return redirect("payments:transaction_history")


@login_required
def export_transactions(request):
    """Export transactions to CSV file."""
    import csv

    from django.http import HttpResponse

    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        messages.error(request, "Wallet not found.")
        return redirect("payments:transaction_history")

    transactions = Transaction.objects.filter(wallet=wallet).order_by("-created_at")

    # The same filters as on the page
    transactions = filter_transactions(transactions, request.GET)

    # Create CSV response
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="transactions.csv"'

    writer = csv.writer(response)
    writer.writerow(
        ["Transaction ID", "Date", "Type", "Amount", "Currency", "Gateway", "Status", "Reference"]
    )

    for txn in transactions:
        writer.writerow(
            [
                txn.transaction_id,
                txn.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                txn.transaction_type,
                str(txn.amount),
                txn.currency,
                txn.payment_gateway,
                txn.status,
                txn.gateway_transaction_id or "",
            ]
        )

    # Log the export
    from .services import WalletSecurityService

    WalletSecurityService.log_activity(
        user=request.user,
        action_type="settings_change",
        description=f"Exported {transactions.count()} transactions to CSV",
        wallet=wallet,
        ip_address=get_client_ip(request),
        user_agent=get_user_agent(request),
        metadata={
            "count": transactions.count(),
            "filters": {k: v.replace("\x00", "") for k, v in request.GET.items() if v},
        },
    )

    return response


@login_required
@consumer_required
@ratelimit(key="user", rate="20/h", method="POST")
def deposit_initiate(request):
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    if request.method == "POST":
        form = DepositForm(request.POST)
        if form.is_valid():
            deposit_amount = form.cleaned_data["amount"]
            payment_method = form.cleaned_data["payment_gateway"]

            if payment_method == "pesapal":
                return begin_checkout(
                    request,
                    amount=deposit_amount,
                    purpose=PURPOSE_DEPOSIT,
                    back_url="payments:deposit_initiate",
                )

            request.session["deposit_amount"] = str(deposit_amount)
            request.session["deposit_gateway"] = payment_method

            if payment_method == "stripe":
                return redirect("payments:deposit_stripe")
            elif payment_method == "paypal":
                return redirect("payments:deposit_paypal")
            elif payment_method == "mpesa":
                return redirect("payments:deposit_mpesa")
            elif payment_method == "cashapp":
                return redirect("payments:deposit_cashapp")
            elif payment_method == "venmo":
                return redirect("payments:deposit_venmo")
            else:
                messages.error(request, "Invalid payment method selected.")
                return redirect("payments:deposit_initiate")
    else:
        form = DepositForm()

    context = {
        "form": form,
        "wallet": wallet,
        "enabled_gateways": enabled_gateways(),
    }

    return render(request, "payments/deposit_initiate.html", context)


@require_gateway("stripe")
@login_required
@ratelimit(key="user", rate="20/h", method="POST")
def deposit_stripe(request):
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    deposit_amount = request.session.get("deposit_amount")

    if not deposit_amount:
        messages.error(request, "Deposit amount not found in session.")
        return redirect("payments:deposit_initiate")

    if request.method == "POST":
        form = StripePaymentMethodForm(request.POST)
        if form.is_valid():
            try:
                deposit_amount_decimal = Decimal(deposit_amount)
                payment_gateway = PaymentGatewayFactory.create_gateway("stripe")

                transaction = Transaction.objects.create(
                    user=request.user,
                    wallet=wallet,
                    amount=deposit_amount_decimal,
                    transaction_type="deposit",
                    payment_gateway="stripe",
                    status="pending",
                    gateway_transaction_id=None,
                )

                # Log deposit initiation
                from .services import WalletSecurityService

                WalletSecurityService.log_activity(
                    user=request.user,
                    action_type="deposit",
                    description=f"Stripe deposit initiated: {settings.DEFAULT_CURRENCY} {deposit_amount_decimal}",
                    wallet=wallet,
                    ip_address=get_client_ip(request),
                    user_agent=get_user_agent(request),
                    metadata={
                        "gateway": "stripe",
                        "amount": str(deposit_amount_decimal),
                        "transaction_id": transaction.id,
                    },
                )

                # Build return URL for Stripe redirect-based payment methods
                return_url = request.build_absolute_uri(reverse("payments:wallet_dashboard"))

                payment_result = payment_gateway.process_payment(
                    amount=deposit_amount_decimal,
                    currency=settings.DEFAULT_CURRENCY,
                    metadata={
                        "payment_method_id": form.cleaned_data["payment_method_id"],
                        "description": f"Wallet deposit - User {request.user.id}",
                        "user_id": request.user.id,
                        "email": request.user.email,
                        "transaction_id": transaction.id,
                        "wallet_id": wallet.id,
                        "return_url": return_url,
                    },
                )

                # Add subscription info to transaction metadata if present in session
                if "subscription_plan_id" in request.session:
                    transaction.metadata["subscription_plan_id"] = request.session[
                        "subscription_plan_id"
                    ]
                if "subscription_renewal_id" in request.session:
                    transaction.metadata["subscription_renewal_id"] = request.session[
                        "subscription_renewal_id"
                    ]
                transaction.save()

                if payment_result["success"]:
                    # Use atomic transaction with row locking for balance update
                    with db_transaction.atomic():
                        # Lock wallet row to prevent race conditions
                        locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                        transaction.status = "completed"
                        transaction.gateway_transaction_id = payment_result.get("transaction_id")
                        transaction.save()
                        locked_wallet.balance += deposit_amount_decimal
                        locked_wallet.save()

                    # Log successful deposit
                    WalletSecurityService.log_activity(
                        user=request.user,
                        action_type="deposit",
                        description=f"Stripe deposit completed: {settings.DEFAULT_CURRENCY} {deposit_amount_decimal}",
                        wallet=locked_wallet,
                        ip_address=get_client_ip(request),
                        user_agent=get_user_agent(request),
                        metadata={
                            "gateway": "stripe",
                            "amount": str(deposit_amount_decimal),
                            "status": "completed",
                        },
                    )

                    # Queue notification task
                    payment_tasks.send_deposit_confirmation.delay(
                        request.user.id,
                        str(deposit_amount_decimal),
                        settings.DEFAULT_CURRENCY,
                        transaction.transaction_id,
                    )

                    # Check if this was for a subscription
                    is_subscription = (
                        "subscription_plan_id" in request.session
                        or "subscription_renewal_id" in request.session
                    )

                    if "deposit_amount" in request.session:
                        del request.session["deposit_amount"]
                    if "deposit_gateway" in request.session:
                        del request.session["deposit_gateway"]

                    if is_subscription:
                        messages.success(
                            request, "Payment successful! Activating your subscription..."
                        )
                        return redirect("payments:subscription_payment_complete")
                    else:
                        messages.success(
                            request,
                            f"Deposit of {settings.DEFAULT_CURRENCY} {deposit_amount_decimal} successful!",
                        )
                        return redirect("payments:wallet_dashboard")
                else:
                    transaction.status = "failed"
                    transaction.save()

                    # Log failed deposit
                    WalletSecurityService.log_activity(
                        user=request.user,
                        action_type="failed_attempt",
                        description=f"Stripe deposit failed: {settings.DEFAULT_CURRENCY} {deposit_amount_decimal}",
                        wallet=wallet,
                        ip_address=get_client_ip(request),
                        user_agent=get_user_agent(request),
                        metadata={
                            "gateway": "stripe",
                            "amount": str(deposit_amount_decimal),
                            "error": payment_result.get("error_message", "Unknown error"),
                        },
                        is_suspicious=False,
                    )

                    messages.error(
                        request,
                        payment_result.get(
                            "error_message", "Payment processing failed. Please try again."
                        ),
                    )
                    return redirect("payments:deposit_stripe")

            except Exception as e:
                # Log exception
                WalletSecurityService.log_activity(
                    user=request.user,
                    action_type="failed_attempt",
                    description=f"Stripe deposit error: {str(e)}",
                    wallet=wallet,
                    ip_address=get_client_ip(request),
                    user_agent=get_user_agent(request),
                    metadata={"gateway": "stripe", "error": str(e)},
                    is_suspicious=True,
                )
                logger.exception("Request failed: %s", request.path)
                messages.error(
                    request, "Something went wrong on our side. Please try again in a few minutes."
                )
                return redirect("payments:deposit_stripe")
    else:
        form = StripePaymentMethodForm()

    context = {
        "form": form,
        "amount": deposit_amount,
        "wallet": wallet,
        "stripe_public_key": settings.STRIPE_PUBLIC_KEY,
    }

    return render(request, "payments/deposit_stripe.html", context)


@require_gateway("paypal")
@login_required
@ratelimit(key="user", rate="20/h", method="POST")
def deposit_paypal(request):
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    deposit_amount = request.session.get("deposit_amount")

    if not deposit_amount:
        messages.error(request, "Deposit amount not found in session.")
        return redirect("payments:deposit_initiate")

    try:
        deposit_amount_decimal = Decimal(deposit_amount)
        payment_gateway = PaymentGatewayFactory.create_gateway("paypal")

        transaction = Transaction.objects.create(
            user=request.user,
            wallet=wallet,
            amount=deposit_amount_decimal,
            transaction_type="deposit",
            payment_gateway="paypal",
            status="pending",
            gateway_transaction_id=None,
        )

        # Log PayPal deposit initiation
        from .services import WalletSecurityService

        WalletSecurityService.log_activity(
            user=request.user,
            action_type="deposit",
            description=f"PayPal deposit initiated: {settings.DEFAULT_CURRENCY} {deposit_amount_decimal}",
            wallet=wallet,
            ip_address=get_client_ip(request),
            user_agent=get_user_agent(request),
            metadata={
                "gateway": "paypal",
                "amount": str(deposit_amount_decimal),
                "transaction_id": transaction.id,
            },
        )

        request.session["paypal_transaction_id"] = transaction.id

        return_url = request.build_absolute_uri(reverse("payments:deposit_paypal_execute"))
        cancel_url = request.build_absolute_uri(reverse("payments:deposit_paypal_cancel"))

        payment_result = payment_gateway.process_payment(
            amount=deposit_amount_decimal,
            currency=settings.DEFAULT_CURRENCY,
            metadata={
                "description": f"Wallet deposit - User {request.user.id}",
                "return_url": return_url,
                "cancel_url": cancel_url,
                "user_id": request.user.id,
                "transaction_id": transaction.id,
                "wallet_id": wallet.id,
            },
        )

        if payment_result["success"]:
            return redirect(payment_result["approval_url"])
        else:
            transaction.status = "failed"
            transaction.save()
            messages.error(
                request, payment_result.get("error_message", "Failed to initiate PayPal payment.")
            )
            return redirect("payments:deposit_initiate")

    except Exception:
        logger.exception("Request failed: %s", request.path)
        messages.error(
            request, "Something went wrong on our side. Please try again in a few minutes."
        )
        return redirect("payments:deposit_initiate")


@require_gateway("paypal")
@login_required
def deposit_paypal_execute(request):
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        messages.error(request, "Wallet not found.")
        return redirect("payments:wallet_dashboard")

    paypal_payment_id = request.GET.get("paymentId")
    paypal_payer_id = request.GET.get("PayerID")
    transaction_id = request.session.get("paypal_transaction_id")

    if not paypal_payment_id or not paypal_payer_id or not transaction_id:
        messages.error(request, "Invalid PayPal callback parameters.")
        return redirect("payments:wallet_dashboard")

    try:
        transaction = get_object_or_404(Transaction, id=transaction_id, wallet=wallet)
        payment_gateway = PaymentGatewayFactory.create_gateway("paypal")

        payment_result = payment_gateway.execute_payment(
            payment_id=paypal_payment_id,
            payer_id=paypal_payer_id,
        )

        if payment_result["success"]:
            # Use atomic transaction with row locking for balance update
            with db_transaction.atomic():
                locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                transaction.status = "completed"
                transaction.gateway_transaction_id = paypal_payment_id
                transaction.save()
                locked_wallet.balance += transaction.amount
                locked_wallet.save()

            # Log successful PayPal deposit
            from .services import WalletSecurityService

            WalletSecurityService.log_activity(
                user=request.user,
                action_type="deposit",
                description=f"PayPal deposit completed: {settings.DEFAULT_CURRENCY} {transaction.amount}",
                wallet=locked_wallet,
                ip_address=get_client_ip(request),
                user_agent=get_user_agent(request),
                metadata={
                    "gateway": "paypal",
                    "amount": str(transaction.amount),
                    "status": "completed",
                },
            )

            # Queue notification task
            payment_tasks.send_deposit_confirmation.delay(
                request.user.id,
                str(transaction.amount),
                settings.DEFAULT_CURRENCY,
                transaction.transaction_id,
            )

            # Check if this was for a subscription
            is_subscription = (
                "subscription_plan_id" in request.session
                or "subscription_renewal_id" in request.session
            )

            if "paypal_transaction_id" in request.session:
                del request.session["paypal_transaction_id"]
            if "deposit_amount" in request.session:
                del request.session["deposit_amount"]
            if "deposit_gateway" in request.session:
                del request.session["deposit_gateway"]

            if is_subscription:
                messages.success(request, "Payment successful! Activating your subscription...")
                return redirect("payments:subscription_payment_complete")
            else:
                messages.success(
                    request,
                    f"Deposit of {settings.DEFAULT_CURRENCY} {transaction.amount} successful!",
                )
                return redirect("payments:wallet_dashboard")
        else:
            transaction.status = "failed"
            transaction.save()

            # Log failed PayPal deposit
            from .services import WalletSecurityService

            WalletSecurityService.log_activity(
                user=request.user,
                action_type="failed_attempt",
                description=f"PayPal deposit failed: {settings.DEFAULT_CURRENCY} {transaction.amount}",
                wallet=wallet,
                ip_address=get_client_ip(request),
                user_agent=get_user_agent(request),
                metadata={
                    "gateway": "paypal",
                    "amount": str(transaction.amount),
                    "error": payment_result.get("error_message", "Unknown error"),
                },
            )

            messages.error(
                request, payment_result.get("error_message", "Payment execution failed.")
            )
            return redirect("payments:deposit_initiate")

    except Exception:
        logger.exception("Request failed: %s", request.path)
        messages.error(
            request, "Something went wrong on our side. Please try again in a few minutes."
        )
        return redirect("payments:wallet_dashboard")


@require_gateway("paypal")
@login_required
def deposit_paypal_cancel(request):
    transaction_id = request.session.get("paypal_transaction_id")

    if transaction_id:
        try:
            transaction = Transaction.objects.get(id=transaction_id)
            transaction.status = "failed"
            transaction.save()
        except Transaction.DoesNotExist:
            pass

        if "paypal_transaction_id" in request.session:
            del request.session["paypal_transaction_id"]

    if "deposit_amount" in request.session:
        del request.session["deposit_amount"]
    if "deposit_gateway" in request.session:
        del request.session["deposit_gateway"]

    messages.warning(request, "PayPal payment was cancelled.")
    return redirect("payments:deposit_initiate")


@require_gateway("mpesa")
@login_required
@ratelimit(key="user", rate="20/h", method="POST")
def deposit_mpesa(request):
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    deposit_amount = request.session.get("deposit_amount")

    if not deposit_amount:
        messages.error(request, "Deposit amount not found in session.")
        return redirect("payments:deposit_initiate")

    if request.method == "POST":
        form = MPesaDepositForm(request.POST)
        if form.is_valid():
            try:
                deposit_amount_decimal = Decimal(deposit_amount)
                phone_number = form.cleaned_data["phone_number"]

                payment_gateway = PaymentGatewayFactory.create_gateway("mpesa")

                transaction = Transaction.objects.create(
                    user=request.user,
                    wallet=wallet,
                    amount=deposit_amount_decimal,
                    transaction_type="deposit",
                    payment_gateway="mpesa",
                    status="pending",
                    gateway_transaction_id=phone_number,
                )

                # Log M-Pesa deposit initiation
                from .services import WalletSecurityService

                WalletSecurityService.log_activity(
                    user=request.user,
                    action_type="deposit",
                    description=f"M-Pesa deposit initiated: {settings.DEFAULT_CURRENCY} {deposit_amount_decimal}",
                    wallet=wallet,
                    ip_address=get_client_ip(request),
                    user_agent=get_user_agent(request),
                    metadata={
                        "gateway": "mpesa",
                        "amount": str(deposit_amount_decimal),
                        "phone": phone_number[-4:],
                    },
                )

                request.session["mpesa_transaction_id"] = transaction.id
                request.session["mpesa_phone_number"] = phone_number

                stk_result = payment_gateway.process_payment(
                    amount=deposit_amount_decimal,
                    currency=settings.DEFAULT_CURRENCY,
                    metadata={
                        "phone_number": phone_number,
                        "reference": f"WALLET-{transaction.id}",
                        "description": f"Wallet deposit - User {request.user.id}",
                    },
                )

                if stk_result["success"]:
                    messages.success(
                        request, "M-Pesa STK Push sent. Please complete the payment on your phone."
                    )
                    return redirect("payments:deposit_mpesa_status")
                else:
                    transaction.status = "failed"
                    transaction.save()
                    messages.error(
                        request,
                        stk_result.get("error_message", "Failed to initiate M-Pesa payment."),
                    )
                    return redirect("payments:deposit_mpesa")

            except Exception:
                logger.exception("Request failed: %s", request.path)
                messages.error(
                    request, "Something went wrong on our side. Please try again in a few minutes."
                )
                return redirect("payments:deposit_mpesa")
    else:
        form = MPesaDepositForm()

    context = {
        "form": form,
        "amount": deposit_amount,
        "wallet": wallet,
    }

    return render(request, "payments/deposit_mpesa.html", context)


@require_gateway("mpesa")
@login_required
def deposit_mpesa_status(request):
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        messages.error(request, "Wallet not found.")
        return redirect("payments:wallet_dashboard")

    transaction_id = request.session.get("mpesa_transaction_id")
    phone_number = request.session.get("mpesa_phone_number")

    if not transaction_id:
        messages.error(request, "M-Pesa transaction not found.")
        return redirect("payments:deposit_initiate")

    try:
        transaction = get_object_or_404(Transaction, id=transaction_id, wallet=wallet)
    except Exception:
        messages.error(request, "Transaction not found.")
        return redirect("payments:wallet_dashboard")

    context = {
        "transaction": transaction,
        "phone_number": phone_number,
        "wallet": wallet,
        "amount": transaction.amount,
        "reference_id": transaction.id,
        "now": timezone.now(),
    }

    return render(request, "payments/deposit_mpesa_status.html", context)


@require_gateway("mpesa")
@login_required
@require_http_methods(["GET", "POST"])
def check_mpesa_status(request, transaction_id=None):
    # transaction_id can come from URL kwarg (api/mpesa/status/<id>/) or
    # from GET/POST body (legacy callers).
    transaction_id = (
        transaction_id or request.GET.get("transaction_id") or request.POST.get("transaction_id")
    )

    if not transaction_id:
        return JsonResponse(
            {
                "success": False,
                "error": "Transaction ID not provided",
            },
            status=400,
        )

    try:
        transaction = Transaction.objects.get(
            transaction_id=transaction_id,
            wallet__user=request.user,
            payment_gateway="mpesa",
        )
    except Transaction.DoesNotExist:
        return JsonResponse(
            {
                "success": False,
                "error": "Transaction not found",
            },
            status=404,
        )

    try:
        payment_gateway = PaymentGatewayFactory.create_gateway("mpesa")

        status_result = payment_gateway.check_payment_status(
            transaction_reference=transaction.gateway_transaction_id,
        )

        if status_result["success"]:
            current_status = status_result.get("status")

            if current_status == "completed" and transaction.status == "pending":
                # Use atomic transaction with row locking for balance update
                with db_transaction.atomic():
                    locked_wallet = Wallet.objects.select_for_update().get(id=transaction.wallet.id)
                    transaction.status = "completed"
                    transaction.save()
                    locked_wallet.balance += transaction.amount
                    locked_wallet.save()

                # Log successful M-Pesa deposit
                from .services import WalletSecurityService

                WalletSecurityService.log_activity(
                    user=request.user,
                    action_type="deposit",
                    description=f"M-Pesa deposit completed: {settings.DEFAULT_CURRENCY} {transaction.amount}",
                    wallet=locked_wallet,
                    ip_address=get_client_ip(request),
                    user_agent=get_user_agent(request),
                    metadata={
                        "gateway": "mpesa",
                        "amount": str(transaction.amount),
                        "status": "completed",
                    },
                )

                if "mpesa_transaction_id" in request.session:
                    del request.session["mpesa_transaction_id"]
                if "mpesa_phone_number" in request.session:
                    del request.session["mpesa_phone_number"]
                if "deposit_amount" in request.session:
                    del request.session["deposit_amount"]
                if "deposit_gateway" in request.session:
                    del request.session["deposit_gateway"]

            return JsonResponse(
                {
                    "success": True,
                    "status": transaction.status,
                    "amount": str(transaction.amount),
                    "currency": settings.DEFAULT_CURRENCY,
                }
            )
        else:
            return JsonResponse(
                {
                    "success": False,
                    "error": status_result.get("error_message", "Failed to check payment status"),
                },
                status=500,
            )

    except Exception:
        logger.exception("Request failed: %s", request.path)
        return JsonResponse(
            {
                "success": False,
                "error": "Something went wrong on our side. Please try again.",
            },
            status=500,
        )


# ============================================================================
# SUBSCRIPTION VIEWS
# ============================================================================


@login_required
@consumer_required
def subscription_plans(request):
    """List all available subscription plans"""
    # Filter plans by user's category (category-specific)
    user_category = (
        request.user.profile.category
        if hasattr(request.user, "profile") and request.user.profile.category
        else None
    )

    if user_category:
        plans = SubscriptionPlan.objects.filter(is_active=True).filter(
            Q(category=user_category) | Q(category__isnull=True)
        )
    else:
        plans = SubscriptionPlan.objects.filter(is_active=True)

    # Get user's current active subscriptions
    user_subscriptions = UserSubscription.objects.filter(
        user=request.user, status="active"
    ).values_list("plan_id", flat=True)

    # Check if user has any active subscription
    has_active_subscription = UserSubscription.objects.filter(
        user=request.user, status="active"
    ).exists()

    context = {
        "plans": plans,
        "user_subscriptions": list(user_subscriptions),
        "has_active_subscription": has_active_subscription,
    }

    return render(request, "payments/subscription_plans.html", context)


@login_required
def subscription_detail(request, plan_id):
    """View details of a specific subscription plan"""
    plan = get_object_or_404(SubscriptionPlan, id=plan_id, is_active=True)
    wallet, created = Wallet.objects.get_or_create(user=request.user)

    # Check if user already has an active subscription to any plan
    has_active_subscription = UserSubscription.objects.filter(
        user=request.user, status="active"
    ).exists()

    # Check if user has this specific plan
    has_this_subscription = UserSubscription.objects.filter(
        user=request.user, plan=plan, status="active"
    ).exists()

    context = {
        "plan": plan,
        "wallet": wallet,
        "has_active_subscription": has_active_subscription,
        "has_this_subscription": has_this_subscription,
    }

    return render(request, "payments/subscription_detail.html", context)


@login_required
@login_required
def subscription_purchase(request, plan_id):
    """Purchase a subscription plan"""
    plan = get_object_or_404(SubscriptionPlan, id=plan_id, is_active=True)
    wallet, created = Wallet.objects.get_or_create(user=request.user)

    # Check if user already has ANY active subscription (block new purchase)
    existing_subscription = UserSubscription.objects.filter(
        user=request.user, status="active"
    ).first()

    if existing_subscription:
        messages.warning(
            request,
            f"You already have {existing_subscription.plan.name} until "
            f"{existing_subscription.end_date:%d %B %Y}. You can choose a new plan after that.",
        )
        return redirect("payments:my_subscriptions")

    if request.method == "POST":
        from .forms import SubscriptionPaymentForm

        form = SubscriptionPaymentForm(
            request.POST, wallet_balance=wallet.balance, plan_price=plan.price
        )

        if form.is_valid():
            payment_method = form.cleaned_data["payment_method"]

            # Handle wallet payment
            if payment_method == "wallet":
                # Quick balance check for user feedback (actual check with lock happens in debit)
                if wallet.balance < plan.price:
                    messages.error(
                        request,
                        "Insufficient wallet balance. Please choose another payment method.",
                    )
                    return redirect("payments:subscription_purchase", plan_id=plan_id)

                # Check spending limits before processing
                from .services import WalletSecurityService

                is_allowed, limit_message = WalletSecurityService.check_spending_limits(
                    wallet, plan.price
                )
                if not is_allowed:
                    messages.error(request, f"Transaction blocked: {limit_message}")
                    return redirect("payments:subscription_purchase", plan_id=plan_id)

                # Debit wallet with atomic transaction and row locking (handles race conditions)
                if not wallet.debit(plan.price):
                    # Debit failed - likely race condition caused insufficient balance
                    messages.error(
                        request,
                        "Insufficient wallet balance. Please choose another payment method.",
                    )
                    return redirect("payments:subscription_purchase", plan_id=plan_id)

                # Create transaction
                Transaction.objects.create(
                    user=request.user,
                    wallet=wallet,
                    transaction_type="subscription_payment",
                    amount=plan.price,
                    currency=settings.PAYMENT_CURRENCY,
                    payment_gateway="wallet",
                    status="completed",
                    metadata={"plan_id": plan.id, "plan_name": plan.name},
                )

                # Create and activate subscription
                subscription = UserSubscription.objects.create(
                    user=request.user, plan=plan, payment_method="wallet", status="pending"
                )
                subscription.activate()

                # Log subscription purchase
                WalletSecurityService.log_activity(
                    user=request.user,
                    action_type="payment",
                    description=f"Subscription purchased: {plan.name} for {settings.PAYMENT_CURRENCY} {plan.price}",
                    wallet=wallet,
                    ip_address=get_client_ip(request),
                    user_agent=get_user_agent(request),
                    metadata={
                        "plan_id": plan.id,
                        "plan_name": plan.name,
                        "amount": str(plan.price),
                    },
                )

                # Create invoice
                Invoice.objects.create(
                    user=request.user,
                    subscription=subscription,
                    amount=plan.price,
                    currency=settings.PAYMENT_CURRENCY,
                    status="paid",
                    due_date=timezone.now(),
                    paid_date=timezone.now(),
                    description=f"Subscription to {plan.name}",
                )

                messages.success(request, f"Successfully subscribed to {plan.name}!")
                return redirect("payments:my_subscriptions")

            # Pesapal: activated only after the payment is verified with Pesapal
            elif payment_method == "pesapal":
                return begin_checkout(
                    request,
                    amount=plan.price,
                    purpose=PURPOSE_SUBSCRIPTION,
                    plan=plan,
                    back_url=reverse("payments:subscription_purchase", args=[plan_id]),
                )

            # Handle other payment methods
            else:
                # Store subscription purchase info in session
                request.session["subscription_plan_id"] = plan_id
                request.session["subscription_payment_method"] = payment_method
                request.session["subscription_amount"] = str(plan.price)

                # Redirect to appropriate payment gateway
                if payment_method == "stripe":
                    return redirect("payments:deposit_stripe")
                elif payment_method == "paypal":
                    return redirect("payments:deposit_paypal")
                elif payment_method == "mpesa":
                    return redirect("payments:deposit_mpesa")
    else:
        from .forms import SubscriptionPaymentForm

        form = SubscriptionPaymentForm(wallet_balance=wallet.balance, plan_price=plan.price)

    context = {
        "plan": plan,
        "wallet": wallet,
        "form": form,
        "enabled_gateways": enabled_gateways(),
    }

    return render(request, "payments/subscription_purchase.html", context)


@login_required
def my_subscriptions(request):
    """View user's subscriptions"""
    active_subscriptions = UserSubscription.objects.filter(
        user=request.user, status="active"
    ).prefetch_related("plan__plan_features", "invoices")

    expired_subscriptions = (
        UserSubscription.objects.filter(user=request.user, status__in=["expired", "cancelled"])
        .prefetch_related("plan__plan_features", "invoices")
        .order_by("-end_date")[:10]
    )

    context = {
        "active_subscriptions": active_subscriptions,
        "expired_subscriptions": expired_subscriptions,
    }

    return render(request, "payments/my_subscriptions.html", context)


@login_required
def subscription_cancel(request, subscription_id):
    """Cancel a subscription"""
    subscription = get_object_or_404(
        UserSubscription, id=subscription_id, user=request.user, status="active"
    )

    if request.method == "POST":
        subscription.cancel_at_period_end()

        # Log subscription cancellation
        from .services import WalletSecurityService

        try:
            wallet = Wallet.objects.get(user=request.user)
            WalletSecurityService.log_activity(
                user=request.user,
                action_type="settings_change",
                description=f"Subscription cancelled: {subscription.plan.name}",
                wallet=wallet,
                ip_address=get_client_ip(request),
                user_agent=get_user_agent(request),
                metadata={
                    "plan_id": subscription.plan.id,
                    "plan_name": subscription.plan.name,
                    "action": "cancelled",
                },
            )
        except Wallet.DoesNotExist:
            pass

        if subscription.is_valid():
            messages.success(
                request,
                f"{subscription.plan.name} will not renew. You keep it until "
                f"{subscription.end_date:%d %B %Y}.",
            )
        else:
            messages.success(
                request, f"Successfully cancelled subscription to {subscription.plan.name}."
            )
        return redirect("payments:my_subscriptions")

    context = {
        "subscription": subscription,
    }

    return render(request, "payments/subscription_cancel.html", context)


@login_required
def subscription_renew(request, subscription_id):
    """Renew an expired or expiring subscription"""
    subscription = get_object_or_404(UserSubscription, id=subscription_id, user=request.user)

    plan = subscription.plan
    wallet, created = Wallet.objects.get_or_create(user=request.user)

    # Check if user has another active subscription
    other_active = (
        UserSubscription.objects.filter(user=request.user, status="active")
        .exclude(id=subscription_id)
        .exists()
    )

    if other_active:
        messages.warning(
            request, "You already have another active plan. You can renew this one when it ends."
        )
        return redirect("payments:my_subscriptions")

    if request.method == "POST":
        from .forms import SubscriptionPaymentForm

        form = SubscriptionPaymentForm(
            request.POST, wallet_balance=wallet.balance, plan_price=plan.price
        )

        if form.is_valid():
            payment_method = form.cleaned_data["payment_method"]

            # Handle wallet payment
            if payment_method == "wallet":
                # debit() checks the balance on the locked row and refuses if it is too low
                if wallet.debit(plan.price):
                    # Create transaction
                    Transaction.objects.create(
                        user=request.user,
                        wallet=wallet,
                        transaction_type="subscription_payment",
                        amount=plan.price,
                        currency=settings.PAYMENT_CURRENCY,
                        payment_gateway="wallet",
                        status="completed",
                        metadata={"plan_id": plan.id, "plan_name": plan.name, "renewal": True},
                    )

                    # Start again, or extend if the plan is still running
                    subscription.activate()

                    # Create invoice
                    Invoice.objects.create(
                        user=request.user,
                        subscription=subscription,
                        amount=plan.price,
                        currency=settings.PAYMENT_CURRENCY,
                        status="paid",
                        due_date=timezone.now(),
                        paid_date=timezone.now(),
                        description=f"Renewal of subscription to {plan.name}",
                    )

                    messages.success(request, f"Successfully renewed subscription to {plan.name}!")
                    return redirect("payments:my_subscriptions")
                else:
                    messages.error(
                        request,
                        "Insufficient wallet balance. Please choose another payment method.",
                    )

            # Pesapal: renewed only after the payment is verified with Pesapal
            elif payment_method == "pesapal":
                return begin_checkout(
                    request,
                    amount=plan.price,
                    purpose=PURPOSE_RENEWAL,
                    subscription=subscription,
                    back_url=reverse("payments:subscription_renew", args=[subscription_id]),
                )

            # Handle other payment methods
            else:
                # Store renewal info in session
                request.session["subscription_renewal_id"] = subscription_id
                request.session["subscription_payment_method"] = payment_method
                request.session["subscription_amount"] = str(plan.price)

                # Redirect to appropriate payment gateway
                if payment_method == "stripe":
                    return redirect("payments:deposit_stripe")
                elif payment_method == "paypal":
                    return redirect("payments:deposit_paypal")
                elif payment_method == "mpesa":
                    return redirect("payments:deposit_mpesa")
    else:
        from .forms import SubscriptionPaymentForm

        form = SubscriptionPaymentForm(wallet_balance=wallet.balance, plan_price=plan.price)

    context = {
        "subscription": subscription,
        "plan": plan,
        "wallet": wallet,
        "form": form,
        "is_renewal": True,
        "enabled_gateways": enabled_gateways(),
    }

    return render(request, "payments/subscription_purchase.html", context)


@require_gateway("stripe", "paypal", "mpesa")
@login_required
def subscription_payment_complete(request):
    """Complete subscription after successful gateway payment"""
    # Check if there's a subscription purchase in session
    plan_id = request.session.get("subscription_plan_id")
    renewal_id = request.session.get("subscription_renewal_id")
    payment_method = request.session.get("subscription_payment_method")

    if not (plan_id or renewal_id) or not payment_method:
        messages.error(request, "Invalid subscription payment session.")
        return redirect("payments:subscription_plans")

    try:
        if renewal_id:
            # Handle renewal
            subscription = UserSubscription.objects.get(id=renewal_id, user=request.user)
            subscription.status = "active"
            subscription.payment_method = payment_method
            subscription.activate()

            # Create invoice
            Invoice.objects.create(
                user=request.user,
                subscription=subscription,
                amount=subscription.plan.price,
                currency=settings.PAYMENT_CURRENCY,
                status="paid",
                due_date=timezone.now(),
                paid_date=timezone.now(),
                description=f"Renewal of subscription to {subscription.plan.name}",
            )

            messages.success(
                request, f"Successfully renewed subscription to {subscription.plan.name}!"
            )
        else:
            # Handle new subscription
            plan = SubscriptionPlan.objects.get(id=plan_id, is_active=True)

            # Create and activate subscription
            subscription = UserSubscription.objects.create(
                user=request.user, plan=plan, payment_method=payment_method, status="pending"
            )
            subscription.activate()

            # Create invoice
            Invoice.objects.create(
                user=request.user,
                subscription=subscription,
                amount=plan.price,
                currency=settings.PAYMENT_CURRENCY,
                status="paid",
                due_date=timezone.now(),
                paid_date=timezone.now(),
                description=f"Subscription to {plan.name}",
            )

            messages.success(request, f"Successfully subscribed to {plan.name}!")

        # Clear session data
        request.session.pop("subscription_plan_id", None)
        request.session.pop("subscription_renewal_id", None)
        request.session.pop("subscription_payment_method", None)
        request.session.pop("subscription_amount", None)

        return redirect("payments:my_subscriptions")

    except (SubscriptionPlan.DoesNotExist, UserSubscription.DoesNotExist):
        messages.error(request, "Subscription not found.")
        return redirect("payments:subscription_plans")


# ============================================================================
# CASHAPP DEPOSIT VIEWS
# ============================================================================


@require_gateway("cashapp")
@login_required
@ratelimit(key="user", rate="20/h", method="POST")
def deposit_cashapp(request):
    """Handle CashApp (Square) deposit"""
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    deposit_amount = request.session.get("deposit_amount")

    if not deposit_amount:
        messages.error(request, "Deposit amount not found in session.")
        return redirect("payments:deposit_initiate")

    if request.method == "POST":
        source_id = request.POST.get("source_id")  # From Square Web Payment SDK

        if not source_id:
            messages.error(request, "Payment information is required.")
            return redirect("payments:deposit_cashapp")

        try:
            deposit_amount_decimal = Decimal(deposit_amount)
            payment_gateway = PaymentGatewayFactory.create_gateway("cashapp")

            if not payment_gateway:
                messages.error(request, "CashApp payment is currently unavailable.")
                return redirect("payments:deposit_initiate")

            # Create transaction record
            transaction = Transaction.objects.create(
                user=request.user,
                wallet=wallet,
                amount=deposit_amount_decimal,
                transaction_type="deposit",
                payment_gateway="cashapp",
                status="pending",
                gateway_transaction_id=None,
            )

            # Process payment
            payment_result = payment_gateway.process_payment(
                amount=deposit_amount_decimal,
                currency=settings.DEFAULT_CURRENCY,
                metadata={
                    "user_id": request.user.id,
                    "transaction_id": transaction.id,
                    "wallet_id": wallet.id,
                    "source_id": source_id,
                    "reference_id": f"DEPOSIT-{transaction.transaction_id}",
                    "description": f"Wallet deposit - User {request.user.id}",
                },
            )

            if payment_result["success"]:
                # Use atomic transaction with row locking for balance update
                with db_transaction.atomic():
                    locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                    transaction.status = "completed"
                    transaction.gateway_transaction_id = payment_result.get("transaction_id")
                    transaction.metadata = payment_result.get("data", {})
                    transaction.save()
                    locked_wallet.balance += deposit_amount_decimal
                    locked_wallet.save()

                # Queue notification task
                payment_tasks.send_deposit_confirmation.delay(
                    request.user.id,
                    str(deposit_amount_decimal),
                    settings.DEFAULT_CURRENCY,
                    transaction.transaction_id,
                )

                if "deposit_amount" in request.session:
                    del request.session["deposit_amount"]
                if "deposit_gateway" in request.session:
                    del request.session["deposit_gateway"]

                messages.success(
                    request,
                    f"Deposit of {settings.DEFAULT_CURRENCY} {deposit_amount_decimal} successful via CashApp!",
                )
                return redirect("payments:wallet_dashboard")
            else:
                transaction.status = "failed"
                transaction.metadata = {"error": payment_result.get("message")}
                transaction.save()
                messages.error(
                    request,
                    payment_result.get("message", "Payment processing failed. Please try again."),
                )
                return redirect("payments:deposit_cashapp")

        except Exception:
            logger.exception("Request failed: %s", request.path)
            messages.error(
                request, "Something went wrong on our side. Please try again in a few minutes."
            )
            return redirect("payments:deposit_cashapp")

    context = {
        "amount": deposit_amount,
        "wallet": wallet,
        "cashapp_app_id": settings.CASHAPP_APP_ID,
        "cashapp_location_id": settings.CASHAPP_LOCATION_ID,
    }

    return render(request, "payments/deposit_cashapp.html", context)


# ============================================================================
# VENMO DEPOSIT VIEWS
# ============================================================================


@require_gateway("venmo")
@login_required
@ratelimit(key="user", rate="20/h", method="POST")
def deposit_venmo(request):
    """Handle Venmo (Braintree) deposit"""
    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    deposit_amount = request.session.get("deposit_amount")

    if not deposit_amount:
        messages.error(request, "Deposit amount not found in session.")
        return redirect("payments:deposit_initiate")

    # Get Braintree client token for frontend
    payment_gateway = PaymentGatewayFactory.create_gateway("venmo")
    client_token = None

    if payment_gateway:
        token_result = payment_gateway.generate_client_token()
        if token_result["success"]:
            client_token = token_result["client_token"]

    if request.method == "POST":
        payment_method_nonce = request.POST.get("payment_method_nonce")  # From Braintree Drop-in

        if not payment_method_nonce:
            messages.error(request, "Payment information is required.")
            return redirect("payments:deposit_venmo")

        try:
            deposit_amount_decimal = Decimal(deposit_amount)

            if not payment_gateway:
                messages.error(request, "Venmo payment is currently unavailable.")
                return redirect("payments:deposit_initiate")

            # Create transaction record
            transaction = Transaction.objects.create(
                user=request.user,
                wallet=wallet,
                amount=deposit_amount_decimal,
                transaction_type="deposit",
                payment_gateway="venmo",
                status="pending",
                gateway_transaction_id=None,
            )

            # Process payment
            payment_result = payment_gateway.process_payment(
                amount=deposit_amount_decimal,
                currency=settings.DEFAULT_CURRENCY,
                metadata={
                    "user_id": request.user.id,
                    "transaction_id": transaction.id,
                    "wallet_id": wallet.id,
                    "payment_method_nonce": payment_method_nonce,
                    "order_id": f"DEPOSIT-{transaction.transaction_id}",
                    "email": request.user.email,
                    "first_name": request.user.first_name,
                    "last_name": request.user.last_name,
                },
            )

            if payment_result["success"]:
                # Use atomic transaction with row locking for balance update
                with db_transaction.atomic():
                    locked_wallet = Wallet.objects.select_for_update().get(id=wallet.id)
                    transaction.status = "completed"
                    transaction.gateway_transaction_id = payment_result.get("transaction_id")
                    transaction.metadata = payment_result.get("data", {})
                    transaction.save()
                    locked_wallet.balance += deposit_amount_decimal
                    locked_wallet.save()

                # Queue notification task
                payment_tasks.send_deposit_confirmation.delay(
                    request.user.id,
                    str(deposit_amount_decimal),
                    settings.DEFAULT_CURRENCY,
                    transaction.transaction_id,
                )

                if "deposit_amount" in request.session:
                    del request.session["deposit_amount"]
                if "deposit_gateway" in request.session:
                    del request.session["deposit_gateway"]

                messages.success(
                    request,
                    f"Deposit of {settings.DEFAULT_CURRENCY} {deposit_amount_decimal} successful via Venmo!",
                )
                return redirect("payments:wallet_dashboard")
            else:
                transaction.status = "failed"
                transaction.metadata = {"error": payment_result.get("message")}
                transaction.save()
                messages.error(
                    request,
                    payment_result.get("message", "Payment processing failed. Please try again."),
                )
                return redirect("payments:deposit_venmo")

        except Exception:
            logger.exception("Request failed: %s", request.path)
            messages.error(
                request, "Something went wrong on our side. Please try again in a few minutes."
            )
            return redirect("payments:deposit_venmo")

    context = {
        "amount": deposit_amount,
        "wallet": wallet,
        "client_token": client_token,
    }

    return render(request, "payments/deposit_venmo.html", context)


# =============================================================================
# USER ANALYTICS VIEWS
# =============================================================================


@login_required
@consumer_required
def financial_insights(request):
    """
    Display financial insights and analytics for the user.
    Shows deposits, spending summaries, monthly breakdown, and trends.
    """
    from .models import Wallet
    from .services import FinancialAnalyticsService

    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    # Get time period from request (default 30 days)
    days = int(request.GET.get("days", 30))
    if days not in [7, 30, 90, 180, 365]:
        days = 30

    # Get financial summary
    summary = FinancialAnalyticsService.get_user_summary(request.user, days=days)

    # Get monthly breakdown (last 6 months)
    monthly_breakdown = FinancialAnalyticsService.get_monthly_breakdown(request.user, months=6)

    # Get transaction breakdown by type
    type_breakdown = FinancialAnalyticsService.get_transaction_breakdown_by_type(
        request.user, days=days
    )

    # Get payment method breakdown
    method_breakdown = FinancialAnalyticsService.get_payment_method_breakdown(
        request.user, days=days
    )

    context = {
        "wallet": wallet,
        "summary": summary,
        "monthly_breakdown": monthly_breakdown,
        "type_breakdown": type_breakdown,
        "method_breakdown": method_breakdown,
        "selected_days": days,
        "period_options": [
            {"value": 7, "label": "Last 7 days"},
            {"value": 30, "label": "Last 30 days"},
            {"value": 90, "label": "Last 3 months"},
            {"value": 180, "label": "Last 6 months"},
            {"value": 365, "label": "Last year"},
        ],
    }

    return render(request, "payments/financial_insights.html", context)


@login_required
@consumer_required
def activity_log(request):
    """
    Display wallet activity log for the user.
    Shows all actions taken on the wallet for security audit, including login history.
    """
    from datetime import timedelta

    from axes.models import AccessAttempt, AccessLog
    from django.utils import timezone

    from .models import Wallet, WalletActivityLog
    from .services import WalletSecurityService

    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = None

    # Get filter parameters
    days = int(request.GET.get("days", 30))
    action_type = request.GET.get("type", None)

    if days not in [7, 30, 90, 180]:
        days = 30

    # Calculate date threshold
    date_threshold = timezone.now() - timedelta(days=days)

    # Get wallet activity logs
    activity_logs = []
    if action_type != "login":
        activity_logs = list(
            WalletSecurityService.get_user_activity_log(
                user=request.user,
                days=days,
                action_type=action_type if action_type and action_type != "login" else None,
            )
        )

    # Get login history from django-axes if no filter or filter is 'login'
    login_history = []
    if not action_type or action_type == "login":
        # Get successful logins
        successful_logins = AccessLog.objects.filter(
            username=request.user.username, attempt_time__gte=date_threshold
        ).order_by("-attempt_time")

        for log in successful_logins:
            login_history.append(
                {
                    "action_type": "login",
                    "get_action_type_display": "Login",
                    "description": f"Successful login from {log.ip_address}",
                    "created_at": log.attempt_time,
                    "ip_address": log.ip_address,
                    "user_agent": log.user_agent,
                    "is_suspicious": False,
                    "is_login_history": True,
                    "logout_time": log.logout_time,
                }
            )

        # Get failed login attempts
        failed_attempts = AccessAttempt.objects.filter(
            username=request.user.username, attempt_time__gte=date_threshold
        ).order_by("-attempt_time")

        for attempt in failed_attempts:
            login_history.append(
                {
                    "action_type": "failed_attempt",
                    "get_action_type_display": "Failed Login Attempt",
                    "description": f"Failed login attempt from {attempt.ip_address} ({attempt.failures_since_start} failures)",
                    "created_at": attempt.attempt_time,
                    "ip_address": attempt.ip_address,
                    "user_agent": attempt.user_agent,
                    "is_suspicious": attempt.failures_since_start >= 3,
                    "is_login_history": True,
                    "failures": attempt.failures_since_start,
                }
            )

    # Combine and sort all activities by date
    if action_type == "login":
        # Only show login history
        all_activities = sorted(login_history, key=lambda x: x["created_at"], reverse=True)
    elif action_type:
        # Only show wallet activities of specific type
        all_activities = activity_logs
    else:
        # Combine wallet activities and login history
        # Convert wallet activity logs to dicts for uniform handling
        wallet_activities = []
        for log in activity_logs:
            wallet_activities.append(
                {
                    "action_type": log.action_type,
                    "get_action_type_display": log.get_action_type_display(),
                    "description": log.description,
                    "created_at": log.created_at,
                    "ip_address": log.ip_address,
                    "is_suspicious": log.is_suspicious,
                    "is_login_history": False,
                }
            )
        all_activities = sorted(
            wallet_activities + login_history, key=lambda x: x["created_at"], reverse=True
        )

    # Get available action types for filter (add login option)
    action_types = list(WalletActivityLog.ACTION_TYPES)
    # Ensure login is in the list
    if ("login", "Login") not in action_types:
        action_types.insert(0, ("login", "Login"))

    context = {
        "wallet": wallet,
        "activity_logs": all_activities,
        "action_types": action_types,
        "selected_days": days,
        "selected_type": action_type,
        "period_options": [
            {"value": 7, "label": "Last 7 days"},
            {"value": 30, "label": "Last 30 days"},
            {"value": 90, "label": "Last 3 months"},
            {"value": 180, "label": "Last 6 months"},
        ],
    }

    return render(request, "payments/activity_log.html", context)


@login_required
@consumer_required
def spending_limits(request):
    """
    View and manage spending limits for the user's wallet.
    """
    from .models import Wallet, WalletSpendingLimit
    from .services import WalletSecurityService

    try:
        wallet = Wallet.objects.get(user=request.user)
    except Wallet.DoesNotExist:
        wallet = Wallet.objects.create(user=request.user, balance=Decimal("0.00"))

    if request.method == "POST":
        limit_type = request.POST.get("limit_type")
        amount = request.POST.get("amount")

        if limit_type and amount:
            try:
                amount_decimal = Decimal(amount)
                if amount_decimal > 0:
                    WalletSecurityService.set_spending_limit(
                        wallet=wallet,
                        limit_type=limit_type,
                        amount=amount_decimal,
                        set_by=request.user,
                    )
                    messages.success(
                        request, f"{limit_type.title()} spending limit set to ${amount_decimal}"
                    )
                else:
                    messages.error(request, "Amount must be greater than 0")
            except (ValueError, TypeError):
                messages.error(request, "Invalid amount specified")

        return redirect("payments:spending_limits")

    # Get current limits
    current_limits = WalletSpendingLimit.objects.filter(wallet=wallet, is_active=True)
    limits_dict = {limit.limit_type: limit for limit in current_limits}

    # Get default limits for display
    default_limits = {
        "daily": WalletSecurityService.DEFAULT_DAILY_LIMIT,
        "weekly": WalletSecurityService.DEFAULT_WEEKLY_LIMIT,
        "monthly": WalletSecurityService.DEFAULT_MONTHLY_LIMIT,
        "per_transaction": WalletSecurityService.DEFAULT_PER_TRANSACTION_LIMIT,
    }

    # Calculate current usage

    daily_spent = WalletSecurityService._get_spent_amount(wallet, days=1)
    weekly_spent = WalletSecurityService._get_spent_amount(wallet, days=7)
    monthly_spent = WalletSecurityService._get_spent_amount(wallet, days=30)

    context = {
        "wallet": wallet,
        "limits_dict": limits_dict,
        "default_limits": default_limits,
        "limit_types": WalletSpendingLimit.LIMIT_TYPES,
        "usage": {
            "daily": daily_spent,
            "weekly": weekly_spent,
            "monthly": monthly_spent,
        },
    }

    return render(request, "payments/spending_limits.html", context)


@login_required
@consumer_required
def user_disputes(request):
    """
    View user's payment disputes.
    """
    from .models import PaymentDispute

    disputes = PaymentDispute.objects.filter(user=request.user).order_by("-created_at")

    context = {
        "disputes": disputes,
    }

    return render(request, "payments/user_disputes.html", context)


@login_required
def create_dispute(request, transaction_id):
    """
    Create a new payment dispute with file upload support and notifications.
    """
    import os

    from .models import PaymentDispute, Transaction
    from .services.notification_service import PaymentNotificationService

    transaction = get_object_or_404(Transaction, transaction_id=transaction_id, user=request.user)

    # Check if dispute already exists
    if PaymentDispute.objects.filter(transaction=transaction).exists():
        messages.error(request, "A dispute already exists for this transaction.")
        return redirect("payments:user_disputes")

    if request.method == "POST":
        reason = request.POST.get("reason")
        description = request.POST.get("description")
        evidence_files = request.FILES.getlist("evidence_files")
        problem = None
        if reason not in dict(PaymentDispute.REASON_CHOICES) or not (description or "").strip():
            problem = "Please provide a reason and description."
        elif len(evidence_files) > 3:
            problem = "Please attach 3 files at most."
        else:
            for file in evidence_files:
                try:
                    check_upload(file, (".pdf", ".jpg", ".jpeg", ".png"), 5)
                except ValidationError as error:
                    problem = f"{file.name}: {error.message}"

        if not problem:
            # Create the dispute
            dispute = PaymentDispute.objects.create(
                user=request.user,
                transaction=transaction,
                reason=reason,
                description=description,
                amount_disputed=transaction.amount,
            )

            # Handle file uploads
            if evidence_files:
                import uuid

                from django.core.files.storage import default_storage

                uploaded_paths = []
                for file in evidence_files:
                    # Generate unique filename
                    file_ext = os.path.splitext(file.name)[1]
                    unique_filename = (
                        f"dispute_{dispute.dispute_id}_{uuid.uuid4().hex[:8]}{file_ext.lower()}"
                    )
                    file_path = f"disputes/{dispute.dispute_id}/{unique_filename}"

                    # Save file
                    saved_path = default_storage.save(file_path, file)
                    uploaded_paths.append(saved_path)

                # Store file paths in dispute
                dispute.evidence_files = ",".join(uploaded_paths)
                dispute.save(update_fields=["evidence_files"])

            # Send notifications
            # 1. Notify user
            PaymentNotificationService.send_dispute_created_notification_to_user(
                user=request.user,
                dispute_id=dispute.dispute_id,
                transaction_id=transaction.transaction_id,
                amount=dispute.amount_disputed,
                priority=dispute.priority,
                sla_deadline=dispute.sla_deadline,
            )

            # 2. Notify staff
            PaymentNotificationService.send_dispute_created_notification_to_staff(
                dispute_id=dispute.dispute_id,
                user_email=request.user.email,
                transaction_id=transaction.transaction_id,
                amount=dispute.amount_disputed,
                reason=dispute.get_reason_display(),
                priority=dispute.priority,
                sla_deadline=dispute.sla_deadline,
            )

            messages.success(
                request,
                f"Dispute {dispute.dispute_id} created successfully. "
                f"Priority: {dispute.get_priority_display()}. "
                f'Expected resolution by {dispute.sla_deadline.strftime("%B %d, %Y")}.',
            )
            return redirect("payments:user_disputes")
        else:
            messages.error(request, problem)

    context = {
        "transaction": transaction,
        "reason_choices": PaymentDispute.REASON_CHOICES,
    }

    return render(request, "payments/create_dispute.html", context)


# =============================================================================
# STAFF/ADMIN ANALYTICS VIEWS
# =============================================================================


@login_required
def staff_analytics_dashboard(request):
    """
    Staff analytics dashboard with comprehensive payment metrics.
    """
    if not user_is_executive(request.user):
        messages.error(request, "Access denied. Executive privileges required.")
        return redirect("dashboard")

    from .services import FinancialAnalyticsService

    # Get dashboard stats
    stats = FinancialAnalyticsService.get_admin_dashboard_stats()

    # Get subscription analytics
    subscription_stats = FinancialAnalyticsService.get_subscription_analytics()

    # Get revenue data for charts (last 30 days)
    revenue_data = FinancialAnalyticsService.get_revenue_by_period("daily", count=30)

    # Get monthly revenue for comparison
    monthly_revenue = FinancialAnalyticsService.get_revenue_by_period("monthly", count=12)

    # Prepare chart data
    import json
    from datetime import timedelta

    from django.utils import timezone

    # Daily volumes for last 7 days
    daily_volumes = []
    daily_volumes_labels = []
    for i in range(7):
        date = timezone.now().date() - timedelta(days=6 - i)
        day_total = (
            Transaction.objects.filter(created_at__date=date, status="completed").aggregate(
                total=Sum("amount")
            )["total"]
            or 0
        )
        daily_volumes.append(float(day_total))
        daily_volumes_labels.append(date.strftime("%a"))

    # Revenue breakdown
    deposits = (
        Transaction.objects.filter(transaction_type="deposit", status="completed").aggregate(
            total=Sum("amount")
        )["total"]
        or 0
    )

    subscriptions = (
        Transaction.objects.filter(
            transaction_type="subscription_payment", status="completed"
        ).aggregate(total=Sum("amount"))["total"]
        or 0
    )

    revenue_breakdown = [
        float(deposits),
        float(subscriptions),
        0,  # Fees placeholder
        0,  # Other placeholder
    ]

    # Subscription counts by plan
    from .models import SubscriptionPlan, UserSubscription

    plans = SubscriptionPlan.objects.all()
    subscription_labels = []
    subscription_counts = []

    for plan in plans:
        count = UserSubscription.objects.filter(plan=plan, status="active").count()
        subscription_labels.append(plan.name)
        subscription_counts.append(count)

    # MRR data for last 6 months
    mrr_months = []
    mrr_values = []
    for i in range(6):
        month_date = timezone.now().date() - timedelta(days=30 * i)
        mrr_months.insert(0, month_date.strftime("%b %Y"))

        # Calculate MRR for this month
        month_mrr = (
            UserSubscription.objects.filter(status="active", start_date__lte=month_date).aggregate(
                total=Sum("plan__price")
            )["total"]
            or 0
        )
        mrr_values.insert(0, float(month_mrr))

    context = {
        "stats": stats,
        "subscription_stats": subscription_stats,
        "revenue_data": revenue_data,
        "monthly_revenue": monthly_revenue,
        "daily_volumes": json.dumps(daily_volumes),
        "daily_volumes_labels": json.dumps(daily_volumes_labels),
        "revenue_breakdown": json.dumps(revenue_breakdown),
        "subscription_labels": json.dumps(subscription_labels),
        "subscription_counts": json.dumps(subscription_counts),
        "mrr_months": json.dumps(mrr_months),
        "mrr_values": json.dumps(mrr_values),
    }

    return render(request, "payments/staff/analytics_dashboard.html", context)


@login_required
def staff_fraud_alerts(request):
    """
    Staff view to manage fraud alerts.
    """
    if not user_is_staff_member(request.user):
        messages.error(request, "You do not have permission to access this page.")
        return redirect("payments:wallet_dashboard")

    from .models import FraudAlert

    # Get filter parameters
    status_filter = request.GET.get("status", "pending")
    alert_type_filter = request.GET.get("type", None)

    # Build query
    alerts = FraudAlert.objects.all().order_by("-created_at")

    if status_filter and status_filter != "all":
        alerts = alerts.filter(status=status_filter)

    if alert_type_filter:
        alerts = alerts.filter(alert_type=alert_type_filter)

    # Get counts by status
    status_counts = {
        "pending": FraudAlert.objects.filter(status="pending").count(),
        "investigating": FraudAlert.objects.filter(status="investigating").count(),
        "resolved": FraudAlert.objects.filter(status="resolved").count(),
        "false_positive": FraudAlert.objects.filter(status="false_positive").count(),
        "confirmed_fraud": FraudAlert.objects.filter(status="confirmed_fraud").count(),
    }

    context = {
        "alerts": alerts[:100],  # Limit to 100 for performance
        "status_counts": status_counts,
        "selected_status": status_filter,
        "selected_type": alert_type_filter,
        "alert_types": FraudAlert.ALERT_TYPES,
        "status_choices": FraudAlert.STATUS_CHOICES,
    }

    return render(request, "payments/staff/fraud_alerts.html", context)


@login_required
def staff_resolve_fraud_alert(request, alert_id):
    """
    Resolve a fraud alert.
    """
    if not user_is_staff_member(request.user):
        messages.error(request, "You do not have permission to access this page.")
        return redirect("payments:wallet_dashboard")

    from .models import FraudAlert
    from .services import WalletSecurityService

    alert = get_object_or_404(FraudAlert, id=alert_id)

    if request.method == "POST":
        new_status = request.POST.get("status")
        resolution_notes = request.POST.get("resolution_notes", "")

        if new_status in dict(FraudAlert.STATUS_CHOICES):
            WalletSecurityService.resolve_fraud_alert(
                alert=alert,
                status=new_status,
                reviewed_by=request.user,
                resolution_notes=resolution_notes,
            )
            messages.success(request, f"Fraud alert resolved as {new_status}.")
        else:
            messages.error(request, "Invalid status selected.")

        return redirect("payments:staff_fraud_alerts")

    context = {
        "alert": alert,
        "status_choices": FraudAlert.STATUS_CHOICES,
    }

    return render(request, "payments/staff/resolve_fraud_alert.html", context)


@login_required
def staff_disputes(request):
    """
    Staff view to manage payment disputes.
    """
    if not user_is_staff_member(request.user):
        messages.error(request, "You do not have permission to access this page.")
        return redirect("payments:wallet_dashboard")

    from .models import PaymentDispute

    # Get filter parameters
    status_filter = request.GET.get("status", "all")

    # Build query
    disputes = PaymentDispute.objects.all().order_by("-created_at")

    if status_filter and status_filter != "all":
        disputes = disputes.filter(status=status_filter)

    # Get counts by status
    status_counts = {
        "open": PaymentDispute.objects.filter(status="open").count(),
        "under_review": PaymentDispute.objects.filter(status="under_review").count(),
        "resolved_favor_user": PaymentDispute.objects.filter(status="resolved_favor_user").count(),
        "resolved_favor_merchant": PaymentDispute.objects.filter(
            status="resolved_favor_merchant"
        ).count(),
        "closed": PaymentDispute.objects.filter(status="closed").count(),
    }

    context = {
        "disputes": disputes[:100],
        "status_counts": status_counts,
        "selected_status": status_filter,
        "status_choices": PaymentDispute.STATUS_CHOICES,
    }

    return render(request, "payments/staff/disputes.html", context)


@login_required
def staff_resolve_dispute(request, dispute_id):
    """
    Resolve a payment dispute with status change notifications.
    """
    if not user_is_staff_member(request.user):
        messages.error(request, "You do not have permission to access this page.")
        return redirect("payments:wallet_dashboard")

    from django.utils import timezone

    from .models import PaymentDispute
    from .services.notification_service import PaymentNotificationService

    dispute = get_object_or_404(PaymentDispute, id=dispute_id)

    if request.method == "POST":
        old_status = dispute.status
        new_status = request.POST.get("status")
        resolution_notes = request.POST.get("resolution_notes", "")
        refund_amount = request.POST.get("refund_amount", "0")

        try:
            refund = Decimal(refund_amount or "0")
            refund_ok = refund.is_finite() and 0 <= refund <= dispute.amount_disputed
        except InvalidOperation:
            refund_ok = False
        if not refund_ok:
            messages.error(
                request, f"The refund must be between 0 and {dispute.amount_disputed:.2f}."
            )
            return redirect("payments:staff_resolve_dispute", dispute_id=dispute.id)

        if new_status in dict(PaymentDispute.STATUS_CHOICES):
            dispute.status = new_status
            dispute.resolution_notes = resolution_notes
            dispute.resolved_at = None if new_status in ("open", "under_review") else timezone.now()
            dispute.amount_refunded = refund

            if not dispute.assigned_to:
                dispute.assigned_to = request.user

            dispute.save()

            # Send status change notification to user
            if old_status != new_status:
                PaymentNotificationService.send_dispute_status_change_notification(
                    user=dispute.user,
                    dispute_id=dispute.dispute_id,
                    old_status=old_status,
                    new_status=new_status,
                    resolution_notes=resolution_notes,
                )

            messages.success(
                request, f"Dispute {dispute.dispute_id}: {dispute.get_status_display()}."
            )
        else:
            messages.error(request, "Invalid status selected.")

        return redirect("payments:staff_disputes")

    context = {
        "dispute": dispute,
        "status_choices": PaymentDispute.STATUS_CHOICES,
    }

    return render(request, "payments/staff/resolve_dispute.html", context)


@login_required
def staff_transactions(request):
    """
    Staff view for transaction monitoring.
    """
    if not user_is_executive(request.user):
        messages.error(request, "Access denied. Executive privileges required.")
        return redirect("dashboard")

    from datetime import timedelta

    from django.utils import timezone

    from .models import Transaction

    # Get filter parameters
    status_filter = request.GET.get("status", "all")
    gateway_filter = request.GET.get("gateway", "all")
    days_filter = int(request.GET.get("days", 7))

    if days_filter not in [1, 7, 30, 90]:
        days_filter = 7

    # Build query
    start_date = timezone.now() - timedelta(days=days_filter)
    transactions = Transaction.objects.filter(created_at__gte=start_date).order_by("-created_at")

    if status_filter and status_filter != "all":
        transactions = transactions.filter(status=status_filter)

    if gateway_filter and gateway_filter != "all":
        transactions = transactions.filter(payment_gateway=gateway_filter)

    # Get summary stats
    total_volume = transactions.filter(status="completed").aggregate(total=Sum("amount"))[
        "total"
    ] or Decimal("0.00")

    failed_count = transactions.filter(status="failed").count()
    pending_count = transactions.filter(status="pending").count()

    context = {
        "transactions": transactions[:200],
        "selected_status": status_filter,
        "selected_gateway": gateway_filter,
        "selected_days": days_filter,
        "total_volume": total_volume,
        "failed_count": failed_count,
        "pending_count": pending_count,
        "status_choices": Transaction.STATUS_CHOICES,
        "gateway_choices": Transaction.GATEWAY_CHOICES,
        "days_options": [
            {"value": 1, "label": "Today"},
            {"value": 7, "label": "Last 7 days"},
            {"value": 30, "label": "Last 30 days"},
            {"value": 90, "label": "Last 90 days"},
        ],
    }

    return render(request, "payments/staff/transactions.html", context)


# ============================================================================
# PDF RECEIPT DOWNLOAD VIEWS
# ============================================================================


@login_required
@ratelimit(key="user", rate="5/m", method="GET")
def download_transaction_receipt(request, transaction_id):
    """
    Download PDF receipt for a transaction.

    Only allows downloads for completed transactions that belong to the user.
    Rate limited to 5 downloads per minute per user.
    """
    from django.core.exceptions import PermissionDenied
    from django.http import Http404, HttpResponse

    from .models import WalletActivityLog
    from .services.pdf_service import PDFReceiptService

    try:
        # Get transaction
        transaction = Transaction.objects.select_related("user").get(transaction_id=transaction_id)

        # Verify ownership
        if transaction.user != request.user and not user_is_staff_member(request.user):
            raise PermissionDenied("You don't have permission to access this receipt.")

        # Only allow downloads for completed or refunded transactions
        if transaction.status not in ["completed", "refunded"]:
            raise PermissionDenied("Receipts are only available for completed transactions.")

        # Generate PDF
        pdf_buffer = PDFReceiptService.generate_transaction_receipt(transaction_id)

        # Log the download for audit
        WalletActivityLog.objects.create(
            user=request.user,
            action_type="settings_change",
            description=f"Downloaded receipt for transaction {transaction_id}",
            ip_address=request.META.get("REMOTE_ADDR"),
            metadata={"transaction_id": transaction_id},
        )

        # Create HTTP response with PDF
        response = HttpResponse(pdf_buffer.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="receipt_{transaction_id}.pdf"'

        return response

    except Transaction.DoesNotExist:
        raise Http404("Transaction not found")


@login_required
@ratelimit(key="user", rate="5/m", method="GET")
def download_invoice_pdf(request, invoice_id):
    """
    Download PDF for an invoice.

    Only allows downloads for invoices that belong to the user.
    Rate limited to 5 downloads per minute per user.
    """
    from django.core.exceptions import PermissionDenied
    from django.http import Http404, HttpResponse

    from .models import WalletActivityLog
    from .services.pdf_service import PDFReceiptService

    try:
        # Get invoice
        invoice = Invoice.objects.select_related("user").get(id=invoice_id)

        # Verify ownership
        if invoice.user != request.user and not user_is_staff_member(request.user):
            raise PermissionDenied("You don't have permission to access this invoice.")

        # Generate PDF
        pdf_buffer = PDFReceiptService.generate_invoice_pdf(invoice_id)

        # Log the download for audit
        WalletActivityLog.objects.create(
            user=request.user,
            action_type="settings_change",
            description=f"Downloaded invoice {invoice.invoice_number}",
            ip_address=request.META.get("REMOTE_ADDR"),
            metadata={"invoice_id": invoice_id, "invoice_number": invoice.invoice_number},
        )

        # Create HTTP response with PDF
        response = HttpResponse(pdf_buffer.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = (
            f'attachment; filename="invoice_{invoice.invoice_number}.pdf"'
        )

        return response

    except Invoice.DoesNotExist:
        raise Http404("Invoice not found")


# ----------------------------------------------------------------------
# FINANCIAL REPORTING VIEWS
# ----------------------------------------------------------------------

from .services.financial_report_service import FinancialReportService  # noqa: E402


@login_required
def investor_dashboard(request):
    """
    Dashboard for Investors to view their portfolio and financial performance.
    """
    # Check if user is an investor (using Group or Profile category ideally)
    # For now, we assume if they access this, they want investor data.
    # In a real app we'd redirect if not authorized.

    context = FinancialReportService.get_investor_dashboard_data(request.user)
    return render(request, "payments/investor_dashboard.html", context)


@login_required
def business_financial_dashboard(request):
    """
    Dashboard for Businesses to view their funding status and cap table.
    """
    if not is_business_account(request.user):
        messages.error(request, "This page is for business accounts.")
        return redirect("dashboard")
    context = FinancialReportService.get_business_dashboard_data(request.user)
    return render(request, "payments/business_financial_dashboard.html", context)


@login_required
def investment_financial_detail(request, investment_id):
    """
    Detailed view of a single investment showing the 80/10/10 split transparency.
    """
    data = FinancialReportService.get_investment_detail(investment_id, request.user)

    if not data:
        messages.error(request, "Investment not found or access denied.")
        return redirect("payments:wallet_dashboard")

    return render(request, "payments/investment_detail.html", data)


@login_required
def staff_financial_dashboard(request):
    """
    Director-level consolidated view of platform financials.
    """
    if not user_is_executive(request.user):
        messages.error(request, "Access denied. Executive privileges required.")
        return redirect("dashboard")

    context = FinancialReportService.get_staff_dashboard_data(request.user)
    return render(request, "payments/staff_financial_dashboard.html", context)


@login_required
def export_report(request):
    """
    Generic export view for reports.
    query params: type=(investor|business|staff), format=(csv|pdf)
    """
    report_type = request.GET.get("type")
    fmt = request.GET.get("format", "csv")

    from django.http import HttpResponse

    from .services.csv_service import CSVReportService
    from .services.financial_report_service import FinancialReportService
    from .services.pdf_service import PDFReportService

    # 1. Fetch Data
    data = {}
    filename = f"report_{report_type}_{timezone.now().date()}"

    if report_type == "investor":
        data = FinancialReportService.get_investor_dashboard_data(request.user)
    elif report_type == "business":
        data = FinancialReportService.get_business_dashboard_data(request.user)
    elif report_type == "staff":
        if not user_is_executive(request.user):
            return HttpResponse("Unauthorized", status=403)
        data = FinancialReportService.get_staff_dashboard_data(request.user)
    else:
        return HttpResponse("Invalid report type", status=400)

    # 2. Generate File
    if fmt == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'

        csv_content = ""
        if report_type == "investor":
            csv_content = CSVReportService.generate_investor_report(data)
        elif report_type == "business":
            csv_content = CSVReportService.generate_business_report(data)
        elif report_type == "staff":
            csv_content = CSVReportService.generate_staff_report(data)

        response.write(csv_content)
        return response

    elif fmt == "pdf":
        response = HttpResponse(content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'

        pdf_buffer = None
        if report_type == "investor":
            pdf_buffer = PDFReportService.generate_investor_report(data)
        elif report_type == "business":
            pdf_buffer = PDFReportService.generate_business_report(data)
        elif report_type == "staff":
            pdf_buffer = PDFReportService.generate_staff_report(data)

        response.write(pdf_buffer.read())
        return response

    return HttpResponse("Invalid format", status=400)


@login_required
@consumer_required
@kyc_required
@ratelimit(key="user", rate="10/h", method="POST", block=False)
def wallet_transfer(request):
    """Step 1: Initiation of funds transfer - generates OTP"""
    from .forms import WalletTransferForm
    from .services import WalletSecurityService
    from .services.wallet_service import WalletService

    sender_wallet, _ = Wallet.objects.get_or_create(user=request.user)

    if request.method == "POST":
        form = WalletTransferForm(request.user, request.POST)
        if getattr(request, "limited", False):
            messages.error(request, "You have started many transfers. Please try again in an hour.")
        elif form.is_valid():
            recipient_email = form.cleaned_data["recipient_email"]
            amount = form.cleaned_data["amount"]
            note = form.cleaned_data["note"]

            is_allowed, limit_message = WalletSecurityService.check_spending_limits(
                sender_wallet, amount
            )
            if not is_allowed:
                messages.error(request, f"Transfer blocked: {limit_message}")
                return redirect("payments:wallet_transfer")

            try:
                # Generate OTP and send email
                WalletService.generate_transfer_otp(request.user, recipient_email, amount)

                # Store transfer details in session
                request.session["pending_transfer"] = {
                    "recipient_id": form.recipient.pk,
                    "recipient_type": account_type_name(form.recipient),
                    "recipient_email": recipient_email,
                    "amount": str(amount),
                    "note": note,
                }

                messages.info(
                    request,
                    "A verification code has been sent to your email. Please enter it to complete the transfer.",
                )
                return redirect("payments:wallet_transfer_verify")

            except Exception:
                logger.exception("Could not start a transfer for user %s", request.user.pk)
                messages.error(request, "We could not start the transfer. Please try again.")
    else:
        form = WalletTransferForm(request.user)

    return render(
        request,
        "payments/wallet_transfer.html",
        {"form": form, "wallet": sender_wallet, "title": "Transfer Funds"},
    )


@login_required
@consumer_required
@kyc_required
def wallet_transfer_verify(request):
    """Step 2: Verification of transfer using OTP"""
    from decimal import Decimal

    from django.contrib.auth.models import User

    from .forms import OTPVerificationForm
    from .services.wallet_service import WalletService

    pending_transfer = request.session.get("pending_transfer")
    if not pending_transfer or "recipient_id" not in pending_transfer:
        messages.error(request, "No pending transfer found. Please start over.")
        return redirect("payments:wallet_transfer")

    sender_wallet = get_object_or_404(Wallet, user=request.user)
    recipient_email = pending_transfer["recipient_email"]
    amount = Decimal(pending_transfer["amount"])
    note = pending_transfer["note"]

    if request.method == "POST":
        form = OTPVerificationForm(request.POST)
        if form.is_valid():
            otp_code = form.cleaned_data["otp_code"]

            # Verify OTP
            if WalletService.verify_transfer_otp(request.user, otp_code, recipient_email, amount):
                # Execute actual transfer
                recipient = get_object_or_404(
                    User, pk=pending_transfer["recipient_id"], is_active=True
                )
                recipient_wallet, _ = Wallet.objects.get_or_create(user=recipient)

                try:
                    result = WalletService.transfer_funds(
                        sender_wallet, recipient_wallet, amount, note
                    )

                    if result["success"]:
                        # Clear session
                        del request.session["pending_transfer"]
                        messages.success(
                            request, f"Successfully transferred ${amount} to {recipient_email}."
                        )
                        return redirect("payments:wallet_dashboard")
                except ValueError as e:
                    del request.session["pending_transfer"]
                    messages.error(request, f"Transfer failed: {e}. No money was moved.")
                    return redirect("payments:wallet_transfer")
            elif WalletService.has_usable_transfer_otp(request.user, recipient_email, amount):
                messages.error(request, "Invalid verification code.")
            else:
                del request.session["pending_transfer"]
                messages.error(
                    request,
                    "This code has expired or was entered wrongly too many times. "
                    "Please start the transfer again.",
                )
                return redirect("payments:wallet_transfer")
    else:
        form = OTPVerificationForm()

    return render(
        request,
        "payments/wallet_transfer_verify.html",
        {
            "form": form,
            "recipient_email": recipient_email,
            "recipient_type": pending_transfer.get("recipient_type"),
            "amount": amount,
            "title": "Verify Transfer",
        },
    )


@login_required
def roi_dashboard(request):
    """ROI projection dashboard for investors."""
    import json

    from payments.services.roi_service import ROIService

    if (
        not hasattr(request.user, "profile")
        or not request.user.profile.category
        or request.user.profile.category.slug != "investor"
    ):
        messages.error(request, "Access denied. Investors only.")
        return redirect("dashboard")

    roi_data = ROIService.get_roi_projection(request.user)

    # Prepare chart data
    chart_labels = []
    chart_values = []
    for inv in roi_data["investments"]:
        chart_labels.append(inv["business"])
        chart_values.append(float(inv["roi"]))

    context = {
        "roi_data": roi_data,
        "chart_labels": json.dumps(chart_labels),
        "chart_values": json.dumps(chart_values),
        "page_title": "ROI Dashboard",
    }
    return render(request, "payments/roi_dashboard.html", context)


@login_required
def export_financial_report(request, format="csv"):
    """Export financial report in CSV or PDF format with optional date range."""
    from datetime import datetime

    from django.utils import timezone

    from payments.services.financial_report_service import FinancialReportService

    # Parse date range from query params
    start_date = None
    end_date = None
    start_str = request.GET.get("start_date", "")
    end_str = request.GET.get("end_date", "")
    if start_str:
        try:
            start_date = datetime.strptime(start_str, "%Y-%m-%d").date()
        except ValueError:
            pass
    if end_str:
        try:
            end_date = datetime.strptime(end_str, "%Y-%m-%d").date()
        except ValueError:
            pass

    user_category = (
        request.user.profile.category.slug
        if hasattr(request.user, "profile") and request.user.profile.category
        else None
    )

    if user_category == "investor":
        if format == "csv":
            csv_data = FinancialReportService.export_investor_report_csv(
                request.user, start_date, end_date
            )
            response = HttpResponse(csv_data, content_type="text/csv")
            response["Content-Disposition"] = (
                f'attachment; filename="investor_report_{timezone.now().strftime("%Y%m%d")}.csv"'
            )
            return response
        elif format == "pdf":
            pdf_data = FinancialReportService.export_investor_report_pdf(
                request.user, start_date, end_date
            )
            response = HttpResponse(pdf_data, content_type="application/pdf")
            response["Content-Disposition"] = (
                f'attachment; filename="investor_report_{timezone.now().strftime("%Y%m%d")}.pdf"'
            )
            return response

    messages.error(request, "Export format not supported or access denied.")
    return redirect("payments:investor_dashboard")


@login_required
def staff_export_report(request, format="csv"):
    """Export staff/director financial report with optional date range."""
    if not user_is_executive(request.user):
        messages.error(request, "Access denied. Executive privileges required.")
        return redirect("dashboard")

    from datetime import datetime

    from django.utils import timezone as tz

    from payments.services.financial_report_service import FinancialReportService

    start_date = None
    end_date = None
    start_str = request.GET.get("start_date", "")
    end_str = request.GET.get("end_date", "")
    if start_str:
        try:
            start_date = datetime.strptime(start_str, "%Y-%m-%d").date()
        except ValueError:
            pass
    if end_str:
        try:
            end_date = datetime.strptime(end_str, "%Y-%m-%d").date()
        except ValueError:
            pass

    if format == "csv":
        csv_data = FinancialReportService.export_staff_report_csv(
            request.user, start_date, end_date
        )
        response = HttpResponse(csv_data, content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="staff_financial_report_{tz.now().strftime("%Y%m%d")}.csv"'
        )
        return response
    elif format == "pdf":
        pdf_data = FinancialReportService.export_staff_report_pdf(
            request.user, start_date, end_date
        )
        response = HttpResponse(pdf_data, content_type="application/pdf")
        response["Content-Disposition"] = (
            f'attachment; filename="staff_financial_report_{tz.now().strftime("%Y%m%d")}.pdf"'
        )
        return response

    messages.error(request, "Unsupported export format.")
    return redirect("payments:staff_financial_dashboard")
