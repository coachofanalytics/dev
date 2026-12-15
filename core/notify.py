"""
Emails to members about things other people did: a message, a proposal, a job application.
"""

import logging

from django.conf import settings
from django.db import transaction

from .tasks import send_member_email

logger = logging.getLogger(__name__)


def notify(user, subject, text, path):
    """
    Queue an email once the current change is saved. `path` is the page to open.
    A queue problem is only logged: what the member did has been saved already.
    """
    if not user.email or not user.is_active:
        return
    link = settings.SITE_URL.rstrip("/") + path
    body = f"Hello {user.get_full_name() or user.username},\n\n{text}\n\nOpen it here: {link}\n"
    email = user.email

    def queue():
        try:
            send_member_email.apply_async(args=(subject, body, email), retry=False)
        except Exception:
            logger.exception("Could not queue an email to a member")

    transaction.on_commit(queue)
