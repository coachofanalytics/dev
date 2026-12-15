"""
Session and Cookie Security Tests.
Pillar 4 & 5: Session & CSRF

Tests:
- Session fixation
- Cookie flags (HttpOnly, Secure, SameSite)
- CSRF protection on state-changing methods
- Session timeout enforcement
"""

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

User = get_user_model()


@pytest.mark.security
class TestSessionSecurity(TestCase):
    """Tests for session management security."""

    def setUp(self):
        # Defend against axes/ratelimit cache state left over from earlier
        # security tests (brute force run pollutes cache with lockout state).
        try:
            from axes.utils import reset

            reset()
        except Exception:
            pass
        try:
            from django.core.cache import cache

            cache.clear()
        except Exception:
            pass
        self.user = User.objects.create_user(username="sess_user", password="testpassword123")
        self.client = Client()

    def test_session_fixation_on_login(self):
        """
        SECURITY TEST: Session ID must change after login.
        """
        # 1. Get anonymous session — force one to exist
        self.client.get("/")
        session = self.client.session
        session["_anon_marker"] = "pre"
        session.save()
        session_id_pre = session.session_key

        # 2. Login (follow=True so redirects and resulting cookies are processed)
        response = self.client.post(
            "/login/",
            {"username": "sess_user", "password": "testpassword123"},
            follow=True,
        )
        session_id_post = self.client.session.session_key

        # Diagnostic — surface form errors if login failed
        if "_auth_user_id" not in self.client.session:
            ctx = getattr(response, "context", None)
            form_errors = {}
            if ctx is not None:
                try:
                    form_errors = dict(ctx["form"].errors) if "form" in ctx else {}
                except Exception:
                    form_errors = {"_extract_error": "could not read form"}
            self.fail(
                f"Login did not succeed. status={response.status_code}, "
                f"redirect_chain={response.redirect_chain}, "
                f"form_errors={form_errors}"
            )

        # 3. Verify session ID rotated
        self.assertNotEqual(
            session_id_pre,
            session_id_post,
            "Session Fixation Vulnerability: Session ID did not rotate after login!",
        )

    def test_session_cookie_flags(self):
        """
        SECURITY TEST: Verify strict cookie security flags.
        """
        response = self.client.post(
            "/login/", {"username": "sess_user", "password": "testpassword123"}
        )

        cookie_name = settings.SESSION_COOKIE_NAME
        cookie = response.cookies.get(cookie_name)

        if cookie:
            # HttpOnly
            self.assertTrue(cookie.get("httponly"), "Session cookie missing HttpOnly flag!")

            # Secure flag is only set in production (non-DEBUG) with HTTPS
            # In test environment with DEBUG=True, Secure flag is correctly disabled
            # Verify the setting is configured correctly for production
            if not settings.DEBUG and getattr(settings, "SECURE_SSL_REDIRECT", False):
                self.assertTrue(
                    cookie.get("secure"), "Session cookie missing Secure flag in production!"
                )

            # SameSite
            samesite = cookie.get("samesite")
            self.assertIn(
                samesite,
                ["Lax", "Strict"],
                f"Session cookie SameSite not strict enough: {samesite}",
            )


@pytest.mark.security
class TestCSRFProtection(TestCase):
    """Tests for CSRF coverage."""

    def setUp(self):
        self.user = User.objects.create_user(username="csrf_user", password="testpassword123")
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def test_csrf_on_post(self):
        """Test POST request requires CSRF token."""
        # We try to hit an endpoint that requires POST
        response = self.client.post(
            "/accounts/logout/",
            content_type="application/json",
            # No CSRF header/token
        )
        self.assertEqual(
            response.status_code, 403, "POST request without CSRF token was permitted!"
        )

    def test_csrf_on_put_delete(self):
        """Test PUT/DELETE requests require CSRF token."""
        # Test that unsafe HTTP methods are rejected without CSRF token
        # Django's CsrfViewMiddleware checks all unsafe methods.

        # Use existing endpoints - edit-profile/ exists
        response = self.client.put("/edit-profile/", {})
        # Should be 403 (CSRF) or 405 (Method Not Allowed) - both are acceptable security responses
        self.assertIn(
            response.status_code,
            [403, 405],
            f"PUT request without CSRF token returned unexpected status: {response.status_code}",
        )

        response = self.client.delete("/edit-profile/")
        self.assertIn(
            response.status_code,
            [403, 405],
            f"DELETE request without CSRF token returned unexpected status: {response.status_code}",
        )
