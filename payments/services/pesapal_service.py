"""
Pesapal API 3.0 client.

Pesapal deliberately leaves the payment outcome out of both the IPN call and the
customer's return redirect: they carry only the OrderTrackingId and our merchant
reference. The only trustworthy source of a payment's status is our own
authenticated GetTransactionStatus call, wrapped by ``get_transaction_status``.

Nothing in this module credits a wallet or changes a Transaction. That happens
only in ``payments.services.pesapal_flow`` after the status has been verified.
"""

import hashlib
import logging
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache

from .base import PaymentGateway

logger = logging.getLogger(__name__)

BASE_URLS = {
    "sandbox": "https://cybqa.pesapal.com/pesapalv3/api",
    "live": "https://pay.pesapal.com/v3/api",
}

# GetTransactionStatus.status_code -> our status. 0 (INVALID) is what Pesapal
# reports for an order that has not been paid yet, so it maps to "pending".
STATUS_CODES = {1: "completed", 2: "failed", 3: "reversed"}

# Access tokens live 5 minutes; refresh a minute early.
TOKEN_CACHE_SECONDS = 240
TOKEN_TIMEOUT_SECONDS = 15
# Calls slower than this are logged as warnings.
SLOW_CALL_SECONDS = 5

MAX_DESCRIPTION_LENGTH = 100
MAX_MERCHANT_REFERENCE_LENGTH = 50


class PesapalError(Exception):
    """Pesapal could not be reached, or rejected the request."""


def _error_text(data: Any) -> str:
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            return f"{err.get('code') or ''} {err.get('message') or ''}".strip() or str(data)
        return str(data.get("message") or data)
    return str(data)


def _to_decimal(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


class PesapalGateway(PaymentGateway):
    """Thin, explicit wrapper around the Pesapal API 3.0 endpoints we use."""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        environment = config.get("environment", "sandbox")
        if environment not in BASE_URLS:
            raise PesapalError(f"Unknown Pesapal environment {environment!r}")
        self.environment = environment
        self.base_url = BASE_URLS[environment]
        self.is_test_mode = environment != "live"
        self.timeout = config.get("timeout", 30)

    @classmethod
    def from_settings(cls) -> "PesapalGateway":
        return cls(
            {
                "consumer_key": settings.PESAPAL_CONSUMER_KEY,
                "consumer_secret": settings.PESAPAL_CONSUMER_SECRET,
                "environment": settings.PESAPAL_ENVIRONMENT,
                "timeout": settings.PESAPAL_REQUEST_TIMEOUT,
            }
        )

    def get_required_config_keys(self) -> list:
        return ["consumer_key", "consumer_secret"]

    # ------------------------------------------------------------------ transport

    def _token_cache_key(self) -> str:
        digest = hashlib.sha256(self.config.get("consumer_key", "").encode()).hexdigest()[:16]
        return f"pesapal:token:{self.environment}:{digest}"

    def _get_token(self) -> str:
        key = self._token_cache_key()
        token = cache.get(key)
        if token:
            return token
        if not self.validate_config():
            raise PesapalError("Pesapal consumer key/secret are not configured")
        data = self._request(
            "post",
            "/Auth/RequestToken",
            json={
                "consumer_key": self.config["consumer_key"],
                "consumer_secret": self.config["consumer_secret"],
            },
            auth=False,
            # Keep token + order creation inside gunicorn's 60s worker timeout.
            timeout=min(self.timeout, TOKEN_TIMEOUT_SECONDS),
        )
        token = data.get("token")
        if not token:
            raise PesapalError(f"Pesapal did not return an access token: {_error_text(data)}")
        cache.set(key, token, TOKEN_CACHE_SECONDS)
        return token

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Optional[dict] = None,
        params: Optional[dict] = None,
        auth: bool = True,
        raise_on_error_body: bool = True,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self._get_token()}"
        started = time.monotonic()
        try:
            response = requests.request(
                method,
                self.base_url + path,
                json=json,
                params=params,
                headers=headers,
                timeout=timeout or self.timeout,
            )
        except requests.RequestException as exc:
            logger.warning(
                "Pesapal %s failed after %.1fs: %s", path, time.monotonic() - started, exc
            )
            raise PesapalError(f"Pesapal {path} unreachable: {exc}") from exc
        elapsed = time.monotonic() - started
        log = logger.warning if elapsed > SLOW_CALL_SECONDS else logger.info
        log("Pesapal %s HTTP %s in %.2fs", path, response.status_code, elapsed)

        try:
            data = response.json()
        except ValueError as exc:
            raise PesapalError(
                f"Pesapal {path} returned non-JSON (HTTP {response.status_code})"
            ) from exc

        if response.status_code >= 400:
            raise PesapalError(f"Pesapal {path} HTTP {response.status_code}: {_error_text(data)}")
        if not isinstance(data, (dict, list)):
            raise PesapalError(f"Pesapal {path} returned an unexpected body")
        if raise_on_error_body and isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and (err.get("code") or err.get("message")):
                raise PesapalError(f"Pesapal {path} error: {_error_text(data)}")
        return data

    # ------------------------------------------------------------------ endpoints

    def register_ipn(self, url: str, notification_type: str = "POST") -> Dict[str, Any]:
        """Register our IPN URL. Returns Pesapal's response, including ``ipn_id``."""
        data = self._request(
            "post",
            "/URLSetup/RegisterIPN",
            json={"url": url, "ipn_notification_type": notification_type},
        )
        if not data.get("ipn_id"):
            raise PesapalError(f"Pesapal did not return an ipn_id: {_error_text(data)}")
        return data

    def list_ipns(self) -> list:
        data = self._request("get", "/URLSetup/GetIpnList")
        return data if isinstance(data, list) else data.get("ipn_list", []) or []

    def submit_order(
        self,
        *,
        merchant_reference: str,
        amount: Decimal,
        currency: str,
        description: str,
        callback_url: str,
        notification_id: str,
        billing_address: Dict[str, str],
    ) -> Dict[str, str]:
        """
        Create a Pesapal order. Returns ``order_tracking_id`` and ``redirect_url``.

        Creating an order is NOT a payment: the customer still has to pay on
        Pesapal's page, and we only learn the outcome from GetTransactionStatus.
        """
        if not merchant_reference or len(merchant_reference) > MAX_MERCHANT_REFERENCE_LENGTH:
            raise PesapalError("Merchant reference must be 1-50 characters")
        if not notification_id:
            raise PesapalError("PESAPAL_IPN_ID is not configured")
        if not (billing_address.get("email_address") or billing_address.get("phone_number")):
            raise PesapalError("Pesapal needs the customer's email address or phone number")

        payload = {
            "id": merchant_reference,
            "currency": currency,
            "amount": float(Decimal(amount).quantize(Decimal("0.01"))),
            "description": description[:MAX_DESCRIPTION_LENGTH],
            "callback_url": callback_url,
            "notification_id": notification_id,
            "billing_address": {k: v for k, v in billing_address.items() if v},
        }
        data = self._request("post", "/Transactions/SubmitOrderRequest", json=payload)

        tracking_id = data.get("order_tracking_id")
        redirect_url = data.get("redirect_url")
        if not tracking_id or not redirect_url:
            raise PesapalError(f"Pesapal order response incomplete: {_error_text(data)}")
        if data.get("merchant_reference") and data["merchant_reference"] != merchant_reference:
            raise PesapalError("Pesapal echoed a different merchant reference")
        host = (urlparse(redirect_url).hostname or "").lower()
        if urlparse(redirect_url).scheme != "https" or not (
            host == "pesapal.com" or host.endswith(".pesapal.com")
        ):
            raise PesapalError(f"Refusing non-Pesapal redirect URL host {host!r}")
        return {"order_tracking_id": tracking_id, "redirect_url": redirect_url}

    def get_transaction_status(self, order_tracking_id: str) -> Dict[str, Any]:
        """
        Ask Pesapal for the authoritative status of an order.

        Returns a normalised dict: ``status`` is one of completed / failed /
        reversed / pending, plus Pesapal's verified amount, currency and
        merchant reference for the caller to check against our records.
        """
        if not order_tracking_id:
            raise PesapalError("No order tracking id")
        # An unpaid order comes back with an informational error object
        # ("Pending Payment"), so the body's error is not fatal here.
        data = self._request(
            "get",
            "/Transactions/GetTransactionStatus",
            params={"orderTrackingId": order_tracking_id},
            raise_on_error_body=False,
        )
        if "status_code" not in data and "payment_status_description" not in data:
            raise PesapalError(f"Pesapal status response unusable: {_error_text(data)}")

        try:
            status_code = (
                int(data.get("status_code")) if data.get("status_code") is not None else None
            )
        except (TypeError, ValueError):
            status_code = None

        return {
            "status": STATUS_CODES.get(status_code, "pending"),
            "status_code": status_code,
            "description": data.get("payment_status_description") or "",
            "amount": _to_decimal(data.get("amount")),
            "currency": (data.get("currency") or "").upper(),
            "merchant_reference": data.get("merchant_reference") or "",
            "confirmation_code": data.get("confirmation_code") or "",
            "payment_method": data.get("payment_method") or "",
            "payment_account": data.get("payment_account") or "",
            "message": data.get("description") or data.get("message") or "",
            "raw": data,
        }

    # ------------------------------------------------- PaymentGateway interface

    def process_payment(
        self, amount: Decimal, currency: str, metadata: Dict[str, Any]
    ) -> Dict[str, Any]:
        # Deliberately unsupported: generic callers (e.g. the retry service)
        # treat success as "money received", which is never true for Pesapal at
        # this point. Use payments.services.pesapal_flow.start_checkout().
        raise NotImplementedError(
            "Pesapal payments are asynchronous; use pesapal_flow.start_checkout()"
        )

    def verify_payment(self, transaction_id: str) -> Dict[str, Any]:
        try:
            result = self.get_transaction_status(transaction_id)
        except PesapalError as exc:
            return {"success": False, "status": "pending", "amount": None, "message": str(exc)}
        return {
            "success": True,
            "status": result["status"],
            "amount": result["amount"],
            "message": result["description"],
        }

    def refund_payment(
        self, transaction_id: str, amount: Optional[Decimal] = None
    ) -> Dict[str, Any]:
        # Refunds are not automated yet; they are issued from the Pesapal
        # merchant dashboard and recorded by staff.
        return {
            "success": False,
            "refund_id": "",
            "message": "Pesapal refunds are issued from the Pesapal merchant dashboard",
        }
