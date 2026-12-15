"""
Template context processors for role-aware navigation.

Exposes the centralized role checks (see accounts.permissions) to every
template, so navigation can branch on executive / staff status without each
view having to pass these flags explicitly.
"""

from .permissions import user_is_executive, user_is_staff_member


def roles(request):
    """Inject ``is_executive`` and ``is_staff_member`` for the current user."""
    user = getattr(request, "user", None)
    if user is None:
        return {}
    return {
        "is_executive": user_is_executive(user),
        "is_staff_member": user_is_staff_member(user),
    }
