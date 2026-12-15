"""
Which payment providers are switched on.

Pesapal is the primary provider. The direct Stripe / PayPal / M-Pesa / CashApp /
Venmo integrations were never verified end to end (for example, the M-Pesa
callback looks transactions up by CheckoutRequestID but the deposit stores the
phone number there, and Safaricom does not send the HMAC header it checks), so
they are switched off by their ENABLE_* settings rather than deleted. When a
provider is off it is hidden from every payment form and its deposit views and
webhooks return 404.

Before re-enabling one: verify it against its sandbox, and fix
``views.subscription_payment_complete``, which activates a subscription from
session data without checking that a payment was actually received.
"""

from functools import wraps

from django.conf import settings
from django.http import Http404

GATEWAY_FLAGS = {
    "pesapal": "ENABLE_PESAPAL",
    "stripe": "ENABLE_STRIPE",
    "paypal": "ENABLE_PAYPAL",
    "mpesa": "ENABLE_MPESA",
    "cashapp": "ENABLE_CASHAPP",
    "venmo": "ENABLE_VENMO",
}

# Display order on payment forms: Pesapal first.
GATEWAY_ORDER = ["pesapal", "stripe", "paypal", "mpesa", "cashapp", "venmo"]


def gateway_enabled(name: str) -> bool:
    flag = GATEWAY_FLAGS.get(name)
    return bool(flag and getattr(settings, flag, False))


def enabled_gateways() -> list:
    return [name for name in GATEWAY_ORDER if gateway_enabled(name)]


def require_gateway(*names):
    """404 the view unless at least one of the named providers is enabled.
    Checked per request, so flipping the setting needs no code change."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not any(gateway_enabled(name) for name in names):
                raise Http404("This payment method is not available.")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
