from django.conf import settings
from django.test import RequestFactory

from payments.webhooks import verify_mpesa_signature, verify_square_signature


def test_rate_limiting_enabled():
    """Verify that axes is enabled and configured."""
    assert "axes" in settings.INSTALLED_APPS
    assert settings.AXES_FAILURE_LIMIT == 5
    assert settings.AXES_COOLOFF_TIME == 1800


def test_mpesa_signature_verification():
    """Verify M-Pesa signature logic rejects unsigned requests."""
    factory = RequestFactory()
    data = {"Body": {"stkCallback": {}}}
    request = factory.post("/webhooks/mpesa/", data=data, content_type="application/json")
    # No headers provided

    # Mock settings.MPESA_PASSKEY just in case
    # Note: verify_mpesa_signature imports settings directly, so we might need to override it if not set
    # But settings.py should have it as empty string default which is fine for this test (should fail)

    is_valid = verify_mpesa_signature(request)
    assert is_valid is False, "Should reject request without signature"


def test_cashapp_signature_verification():
    """Verify CashApp signature logic rejects unsigned requests."""
    factory = RequestFactory()
    request = factory.post("/webhooks/cashapp/", data={}, content_type="application/json")

    is_valid = verify_square_signature(request)
    assert is_valid is False, "Should reject request without signature"


def test_session_settings():
    """Verify critical session security settings."""
    assert settings.SESSION_COOKIE_HTTPONLY is True
    # In production these are True, but checking they are present in checking logic
    # settings.py has `if not DEBUG: SESSION_COOKIE_SECURE = True`
    # We can check if the logic exists in the file content, or just check the defaults if DEBUG=True
