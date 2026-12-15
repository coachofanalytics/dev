"""
One person may use the same email address for accounts of different types, for example an investor and
a business account. Two accounts of the same type can never share an address.
"""

from django.contrib.auth.models import User
from django.db import connection

from .permissions import user_is_staff_member

STAFF = "staff"


def account_type(user):
    """ "staff", the slug of the member's category, or None while no type has been chosen."""
    if user_is_staff_member(user):
        return STAFF
    profile = getattr(user, "profile", None)
    if profile is None or profile.category is None:
        return None
    # Google members start as "individual" until they pick a type themselves
    progress = getattr(user, "onboarding_progress", None)
    if progress is not None and not progress.category_selected:
        return None
    return profile.category.slug


def account_type_name(user):
    if user_is_staff_member(user):
        return "Staff"
    profile = getattr(user, "profile", None)
    return profile.category.name if profile and profile.category else "Member"


def accounts_with_email(email, exclude=None):
    users = User.objects.filter(email__iexact=email).select_related(
        "profile__category", "onboarding_progress", "staff"
    )
    return users.exclude(pk=exclude.pk) if exclude is not None else users


def email_is_taken(email, kind, exclude=None):
    """True if another account of this type already uses the address."""
    if not email or kind is None:
        return False
    return any(account_type(other) == kind for other in accounts_with_email(email, exclude))


def lock_email(email):
    """
    Call inside a transaction, before the check. Two requests for one address then wait for each other,
    so a double click cannot create the same account twice.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [email.lower()])


TAKEN = (
    "This email address already has an account of this type. Log in to it, "
    "or choose a different account type."
)
