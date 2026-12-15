"""
Pesapal endpoints: IPN, customer return (callback_url), and the status page.

The IPN and the return URL are untrusted hints. Both hand off to
``pesapal_flow.apply_status_hint``, which checks the ids against our records and
fetches the real status from Pesapal before anything changes.
"""

import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods
from django_ratelimit.decorators import ratelimit

from .models import Transaction
from .services import pesapal_flow
from .services.pesapal_service import PesapalError

logger = logging.getLogger("payments.pesapal")


def real_client_ip(request) -> str:
    """
    The connecting IP as nginx saw it. nginx sets X-Real-IP to $remote_addr and
    overwrites anything the client sent, unlike X-Forwarded-For whose leading
    entries are client-controlled. Gunicorn only listens on a local socket.
    """
    return (request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR") or "").strip()


def _ip_key(group, request):
    return real_client_ip(request) or "unknown"


def _hint_params(request) -> dict:
    """Pesapal sends the same three fields as query params (GET IPN, callback)
    or as a JSON / form body (POST IPN)."""
    data = {}
    if request.method == "POST":
        if request.content_type == "application/json":
            try:
                body = json.loads(request.body or b"{}")
                if isinstance(body, dict):
                    data = body
            except (ValueError, UnicodeDecodeError):
                data = {}
        else:
            data = request.POST.dict()
    merged = {**request.GET.dict(), **data}
    return {
        "tracking_id": str(merged.get("OrderTrackingId") or "")[:100],
        "reference": str(merged.get("OrderMerchantReference") or "")[:100],
        "notification_type": str(merged.get("OrderNotificationType") or "")[:40],
    }


# =============================================================================
# Starting a checkout (called from the deposit and subscription views)
# =============================================================================


def begin_checkout(request, *, amount, purpose, plan=None, subscription=None, back_url):
    """Create the Pesapal order and show our checkout page with Pesapal's form embedded."""
    try:
        txn = pesapal_flow.start_checkout(
            user=request.user,
            amount=amount,
            purpose=purpose,
            plan=plan,
            subscription=subscription,
        )
    except pesapal_flow.PesapalNotConfigured as exc:
        logger.error("Pesapal checkout unavailable: %s", exc)
        messages.error(
            request, "Online payments are temporarily unavailable. Please try again later."
        )
        return redirect(back_url)
    except PesapalError:
        messages.error(
            request, "We could not reach Pesapal to start your payment. Please try again."
        )
        return redirect(back_url)

    return redirect("payments:pesapal_checkout", transaction_id=txn.transaction_id)


@login_required
def pesapal_checkout(request, transaction_id):
    """
    Our own checkout page: Pesapal's payment form (built to be embedded) runs
    in an iframe so the customer never leaves Biashara Bridges.
    """
    txn = _own_pesapal_txn(request, transaction_id)
    payment_url = (txn.metadata or {}).get("pesapal_redirect_url")
    if txn.status != "pending" or not payment_url:
        return redirect("payments:pesapal_status", transaction_id=txn.transaction_id)
    meta = txn.metadata or {}
    return render(
        request,
        "payments/pesapal_checkout.html",
        {
            "transaction": txn,
            "payment_url": payment_url,
            "purpose": meta.get("purpose", "deposit"),
            "plan_name": meta.get("plan_name", ""),
            "cancel_url": _next_url(txn),
        },
    )


# =============================================================================
# IPN (server-to-server notification from Pesapal)
# =============================================================================


@csrf_exempt
@require_http_methods(["GET", "POST"])
@ratelimit(key=_ip_key, rate="120/m", block=True)
def pesapal_ipn(request):
    params = _hint_params(request)
    source_ip = real_client_ip(request)
    ack = {
        "orderNotificationType": params["notification_type"],
        "orderTrackingId": params["tracking_id"],
        "orderMerchantReference": params["reference"],
    }

    if not settings.ENABLE_PESAPAL:
        raise Http404

    allowed = settings.PESAPAL_IPN_ALLOWED_IPS
    if allowed and source_ip not in allowed:
        logger.warning("Pesapal IPN rejected from non-allowlisted IP %s: %s", source_ip, params)
        return JsonResponse({**ack, "status": 500}, status=403)

    logger.info("Pesapal IPN from %s: %s", source_ip, params)
    try:
        outcome = pesapal_flow.apply_status_hint(
            order_tracking_id=params["tracking_id"],
            merchant_reference=params["reference"],
            source="ipn",
        )
    except Exception:
        logger.exception("Pesapal IPN processing crashed for %s", params)
        return JsonResponse({**ack, "status": 500}, status=500)

    if outcome in pesapal_flow.PROCESSED_OUTCOMES:
        return JsonResponse({**ack, "status": 200})
    if outcome == pesapal_flow.OUTCOME_UNAVAILABLE:
        # Could not verify right now; a 500 tells Pesapal to send it again.
        return JsonResponse({**ack, "status": 500}, status=500)
    # invalid / unknown / tracking mismatch: never acted on.
    status_code = 400 if outcome == pesapal_flow.OUTCOME_INVALID else 404
    return JsonResponse({**ack, "status": 500}, status=status_code)


# =============================================================================
# Customer return (Pesapal's callback_url)
# =============================================================================


# Same-origin framing allowed: if Pesapal loads the return URL inside the
# embedded form's iframe, the status page it leads to breaks out to the top.
@xframe_options_sameorigin
@require_GET
@ratelimit(key=_ip_key, rate="30/m", block=True)
def pesapal_return(request):
    params = _hint_params(request)
    if not settings.ENABLE_PESAPAL:
        raise Http404
    try:
        pesapal_flow.apply_status_hint(
            order_tracking_id=params["tracking_id"],
            merchant_reference=params["reference"],
            source="callback",
        )
    except Exception:
        # The IPN and reconciliation will still settle it; never 500 the customer.
        logger.exception("Pesapal return processing crashed for %s", params)

    reference = params["reference"]
    if pesapal_flow.MERCHANT_REFERENCE_RE.match(reference):
        return redirect("payments:pesapal_status", transaction_id=reference)
    messages.info(request, "We could not match that payment. Check your wallet for its status.")
    return redirect("payments:wallet_dashboard")


# =============================================================================
# Status page for the customer
# =============================================================================


def _own_pesapal_txn(request, transaction_id):
    return get_object_or_404(
        Transaction,
        transaction_id=transaction_id,
        user=request.user,
        payment_gateway=pesapal_flow.GATEWAY,
    )


def _next_url(txn):
    if (txn.metadata or {}).get("purpose") in pesapal_flow.SUBSCRIPTION_PURPOSES:
        return reverse("payments:my_subscriptions")
    return reverse("payments:wallet_dashboard")


@xframe_options_sameorigin
@login_required
def pesapal_status(request, transaction_id):
    txn = _own_pesapal_txn(request, transaction_id)
    return render(
        request,
        "payments/pesapal_status.html",
        {
            "transaction": txn,
            "next_url": _next_url(txn),
            "purpose": (txn.metadata or {}).get("purpose", "deposit"),
            "plan_name": (txn.metadata or {}).get("plan_name", ""),
        },
    )


@login_required
@require_GET
@ratelimit(key="user", rate="30/m", block=True)
def pesapal_status_json(request, transaction_id):
    txn = _own_pesapal_txn(request, transaction_id)
    if txn.status == "pending":
        pesapal_flow.verify_transaction(txn, source="status_poll")
        txn.refresh_from_db()
    meta = txn.metadata or {}
    return JsonResponse(
        {
            "status": txn.status,
            "amount": str(txn.amount),
            "currency": txn.currency,
            "subscription_activated": bool(meta.get("subscription_id")),
            "note": meta.get("subscription_note", ""),
            "failure_reason": meta.get("failure_reason", "") if txn.status == "failed" else "",
            "next_url": _next_url(txn),
        }
    )
