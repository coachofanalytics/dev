"""
Django-Axes signal handlers for audit logging integration.

Connects Axes brute-force protection events with the audit logging system
to ensure all security events are recorded in the database for compliance.
"""

from typing import Any

from axes.signals import user_locked_out
from django.dispatch import receiver
from django.http import HttpRequest

from audit.services.audit_service import AuditService


@receiver(user_locked_out)
def log_user_lockout(
    sender: Any, request: HttpRequest, username: str = None, ip_address: str = None, **kwargs: Any
) -> None:
    """
    Log account lockout events from Django-Axes to audit database.

    This ensures compliance requirements are met by storing all
    security-related events in an immutable audit log.

    Args:
        sender: The sender class
        request: HttpRequest object
        username: Username that was locked out
        ip_address: IP address that was locked out
        **kwargs: Additional arguments
    """
    # Get credentials from request if username not provided
    if not username:
        credentials = kwargs.get("credentials", {})
        username = credentials.get("username", "unknown")

    # Log to audit system with high severity
    AuditService.log_event(
        event_type="account_locked",
        description=f"Account locked due to excessive failed login attempts: {username}",
        username=username,
        request=request,
        severity="critical",
        metadata={
            "locked_username": username,
            "locked_ip": ip_address or AuditService._get_client_ip(request),
            "failure_limit": 5,  # From AXES_FAILURE_LIMIT
            "lockout_duration_seconds": 1800,  # From AXES_COOLOFF_TIME
            "reason": "excessive_failed_login_attempts",
        },
    )

    # Also log to LoginHistory with blocked status
    AuditService.log_login_attempt(
        username=username,
        status="blocked",
        request=request,
        failure_reason="account_locked",
        risk_score=100,  # Maximum risk for locked accounts
        metadata={"lockout_event": True, "axes_triggered": True},
    )
