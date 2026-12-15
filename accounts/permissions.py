"""
Centralized staff / executive access checks.

The custom ``Role`` model (linked to a ``User`` through the ``Staff`` model) is
the single source of truth for internal permissions. All staff and executive
gating should go through the helpers here rather than checking ``is_staff``,
Django groups, or ``user.staff.role.<flag>`` directly — those scattered checks
were inconsistent (three different notions of "executive") and crashed when a
Staff member had no Role assigned.

Staff and executive keep distinct capabilities:
- ``user_is_staff_member``  -> may enter the internal staff area at all.
- ``user_has_capability``   -> a specific ``Role.can_*`` management permission.
- ``user_is_executive``     -> may open the executive (platform oversight) dashboard.

Superusers satisfy every check (standard Django semantics).
"""

from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect


def _active_staff(user):
    """Return the user's active Staff record, or None."""
    staff = getattr(user, "staff", None)
    if staff is not None and staff.is_active:
        return staff
    return None


def user_is_staff_member(user) -> bool:
    """
    True if the user may access the internal staff area.

    Superusers and Django ``is_staff`` users always qualify; otherwise the user
    must have an active Staff record.
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    return _active_staff(user) is not None


def user_has_capability(user, capability: str) -> bool:
    """
    True if the user's role grants ``capability`` (one of the ``Role`` ``can_*``
    boolean fields). Superusers always qualify. Safe when the user has no Staff
    record or no Role assigned (returns False rather than raising).
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    staff = _active_staff(user)
    role = staff.role if staff else None
    return bool(role and getattr(role, capability, False))


def user_is_executive(user) -> bool:
    """True if the user may access the executive (platform oversight) dashboard."""
    return user_has_capability(user, "can_view_executive_dashboard")


def consumer_required(view_func):
    """
    Restrict a view to member (consumer) accounts.

    Internal users — staff, executives, superusers — are redirected away from
    consumer-only features (personal wallet, subscriptions, KYC, etc.); they
    have no such accounts. Place below ``@login_required`` so anonymous users
    are sent to login first.
    """

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if user_is_staff_member(request.user):
            messages.info(request, "That area is for member accounts.")
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)

    return _wrapped
