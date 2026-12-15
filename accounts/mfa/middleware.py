"""
MFA Enforcement Middleware

Ensures users with MFA enabled complete verification after login.
Redirects unauthenticated MFA users to the verification page.
"""

import logging

from django.shortcuts import redirect

logger = logging.getLogger(__name__)


class MFAEnforcementMiddleware:
    """
    Middleware to enforce MFA verification for users with MFA enabled.

    If a user has logged in but hasn't completed MFA verification,
    they will be redirected to the MFA verification page for all
    protected routes.
    """

    # URLs that should be accessible without MFA verification
    EXEMPT_URLS = [
        "/mfa/verify/",
        "/mfa/verify/backup/",
        "/logout/",
        "/login/",
        "/static/",
        "/admin/",
    ]

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Skip for unauthenticated users
        if not request.user.is_authenticated:
            return self.get_response(request)

        # Skip for exempt URLs
        path = request.path
        for exempt_url in self.EXEMPT_URLS:
            if path.startswith(exempt_url):
                return self.get_response(request)

        # Check if MFA verification is pending
        if request.session.get("mfa_pending"):
            # Verify MFA is actually still enabled before enforcing
            # (MFA could have been disabled by admin while session was active)
            try:
                from accounts.mfa.models import MFADevice

                has_active_mfa = MFADevice.objects.filter(
                    user=request.user, is_active=True
                ).exists()

                if has_active_mfa:
                    # User has logged in but hasn't verified MFA
                    logger.debug(
                        f"MFA pending for user {request.user.username}, redirecting to verify"
                    )
                    return redirect("mfa:verify")
                else:
                    # MFA was disabled - clear stale session flags
                    request.session.pop("mfa_pending", None)
                    request.session.pop("mfa_user_id", None)
                    logger.info(f"Cleared stale MFA session flags for user {request.user.username}")
            except Exception as e:
                logger.error(f"Error checking MFA status in pending check: {str(e)}")

        # Check if user has MFA enabled but session doesn't show verified
        # This handles cases where session might have been tampered with
        if not request.session.get("mfa_verified"):
            try:
                from accounts.mfa.models import MFADevice

                mfa_device = MFADevice.objects.filter(user=request.user, is_active=True).first()

                if mfa_device:
                    # User has MFA but it's not verified in this session
                    # This could happen if session was created without going through login
                    # CRITICAL: Set ALL required session variables before logout
                    from django.contrib.auth import logout

                    user_id = request.user.id
                    redirect_url = request.path

                    # Logout user to prevent access without MFA
                    logout(request)

                    # Set session variables for MFA verification
                    request.session["mfa_user_id"] = user_id
                    request.session["mfa_pending"] = True
                    request.session["mfa_redirect_url"] = redirect_url

                    logger.warning(
                        f"MFA device found but not verified for user ID {user_id}, redirecting to verify"
                    )
                    return redirect("mfa:verify")
            except Exception as e:
                logger.error(f"Error checking MFA status: {str(e)}")

        return self.get_response(request)


class MFASessionMixin:
    """
    Mixin for views that need to check MFA status.
    Can be used in class-based views.
    """

    @staticmethod
    def mark_mfa_verified(request):
        """Mark the session as MFA verified."""
        request.session["mfa_verified"] = True
        request.session.pop("mfa_pending", None)
        request.session.pop("mfa_user_id", None)
        logger.info(f"MFA verified for user {request.user.username}")

    @staticmethod
    def is_mfa_verified(request):
        """Check if the session has completed MFA verification."""
        return request.session.get("mfa_verified", False)

    @staticmethod
    def clear_mfa_session(request):
        """Clear MFA-related session data (e.g., on logout)."""
        request.session.pop("mfa_verified", None)
        request.session.pop("mfa_pending", None)
        request.session.pop("mfa_user_id", None)
