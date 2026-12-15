"""
Authorization helpers for KYC review.

A user can approve/reject KYC documents if they are:
  - Django superuser or have is_staff=True, OR
  - An active member of the custom accounts.Staff model
"""


def is_identity_verified(user):
    """True once staff have approved the user's identity document."""
    from .models import KYCVerificationLevel

    return KYCVerificationLevel.objects.filter(user=user, identity_verified=True).exists()


def can_review_kyc(user):
    if not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    staff = getattr(user, "staff", None)
    return bool(staff and staff.is_active)
