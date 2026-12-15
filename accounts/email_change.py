"""
Changing the email of an account. The new address must answer a confirmation email first, and two
accounts of the same type cannot share an address (accounts/shared_email.py).
"""

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse

from .shared_email import account_type, email_is_taken, lock_email

SALT = "accounts.email-change"
MAX_AGE_SECONDS = 24 * 60 * 60


def send_confirmation(user, new_email):
    token = signing.dumps({"user": user.pk, "from": user.email, "to": new_email}, salt=SALT)
    link = settings.SITE_URL.rstrip("/") + reverse("confirm_email_change", args=[token])
    send_mail(
        "Confirm your new email address - Biashara Bridges",
        f"Hello {user.get_full_name() or user.username},\n\n"
        f"Please confirm that {new_email} is your new email address by opening this link:\n\n"
        f"{link}\n\n"
        "The link works for 24 hours, while you are logged in. If you did not ask for this, "
        "ignore this email and nothing will change.\n",
        settings.DEFAULT_FROM_EMAIL,
        [new_email],
    )


def confirm(user, token):
    """Apply a confirmed change. Returns (changed, message for the member)."""
    try:
        data = signing.loads(token, salt=SALT, max_age=MAX_AGE_SECONDS)
    except signing.BadSignature:
        return False, "This link has expired or is not valid. Please change your email again."
    if data["user"] != user.pk or data["from"] != user.email:
        return False, "This link does not belong to the account you are logged in with."

    from allauth.account.models import EmailAddress

    old_email = user.email
    with transaction.atomic():
        lock_email(data["to"])
        if email_is_taken(data["to"], account_type(user), user):
            return False, "Another account of the same type already uses this email address."
        user.email = data["to"]
        user.save(update_fields=["email"])
        EmailAddress.objects.filter(user=user).delete()
        # allauth keeps one verified record per address; a second account does without
        if not EmailAddress.objects.filter(email__iexact=user.email, verified=True).exists():
            EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    if old_email:
        send_mail(
            "Your email address was changed - Biashara Bridges",
            f"The email address of your account {user.username} was changed to {user.email}.\n\n"
            "If this was not you, please contact support at once.\n",
            settings.DEFAULT_FROM_EMAIL,
            [old_email],
            fail_silently=True,
        )
    return True, f"Your email address is now {user.email}."
