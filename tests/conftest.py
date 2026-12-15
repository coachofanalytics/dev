from pathlib import Path

import pytest


def pytest_ignore_collect(collection_path, config):
    """Ignore legacy unit test files that were moved into app-specific
    subpackages to avoid duplicate collection.

    This deliberately excludes files directly under `tests/unit/` that
    follow the `test_*.py` pattern, while allowing files inside
    `tests/unit/<app>/` to be collected.

    pytest 9 passes `collection_path` (a pathlib.Path); the old `path` argument was removed.
    """
    p = Path(str(collection_path))
    try:
        if (
            p.parent.name == "unit"
            and p.parent.parent.name == "tests"
            and p.name.startswith("test_")
            and p.suffix == ".py"
        ):
            return True
    except Exception:
        return False
    return False


from django.apps import apps  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.signals import (  # noqa: E402
    user_logged_in,
    user_logged_out,
    user_login_failed,
)
from django.db.models.signals import post_save  # noqa: E402

import audit.signals as audit_signals  # noqa: E402


@pytest.fixture(autouse=True)
def disable_audit_signals_in_tests_subdir():
    """Disconnect the noisy audit signals during tests under `tests/`.

    Audit signals write extra rows on every user/transaction/subscription
    change, which is unnecessary noise for unit/integration tests. The
    UserProfile auto-creation signal is intentionally LEFT CONNECTED — many
    tests rely on `user.profile` existing after `User.objects.create_user`.
    """
    User = get_user_model()
    disconnects = []

    def _disconnect(signal, receiver, sender=None):
        try:
            ok = signal.disconnect(receiver, sender=sender)
            if ok:
                disconnects.append((signal, receiver, sender))
        except Exception:
            pass

    # Audit signal handlers (kept disconnected; do NOT touch profile signals)
    _disconnect(post_save, audit_signals.log_user_changes, sender=User)
    _disconnect(user_logged_in, audit_signals.log_user_login)
    _disconnect(user_logged_out, audit_signals.log_user_logout)
    _disconnect(user_login_failed, audit_signals.log_failed_login)

    for app_label, model_name, handler in [
        ("payments", "Transaction", audit_signals.log_transaction_created),
        ("payments", "UserSubscription", audit_signals.log_subscription_created),
        ("marketplace", "BusinessProfile", audit_signals.log_business_profile_changes),
        ("marketplace", "InvestmentOpportunity", audit_signals.log_investment_opportunity),
        ("marketplace", "JobApplication", audit_signals.log_job_application),
    ]:
        try:
            model = apps.get_model(app_label, model_name)
            _disconnect(post_save, handler, sender=model)
        except Exception:
            pass

    yield

    for signal, receiver, sender in disconnects:
        try:
            if sender is not None:
                signal.connect(receiver, sender=sender)
            else:
                signal.connect(receiver)
        except Exception:
            pass


@pytest.fixture(autouse=True)
def disable_rate_limiting(settings):
    """Disable rate limiting during tests."""
    settings.API_THROTTLE_RATE_AUTHENTICATED = "100000/hour"
    settings.API_THROTTLE_RATE_ANON = "100000/hour"
    settings.API_THROTTLE_BURST_RATE = "100000/minute"
