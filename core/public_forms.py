"""
Shared handling for the public website forms: check, save, then show a success message.
"""

import logging

from django.db import transaction
from django.shortcuts import redirect
from django_ratelimit.core import is_ratelimited

from .tasks import send_public_form_notification

logger = logging.getLogger(__name__)

SESSION_KEY = "public_form_sent"
RATE = "10/h"


def _notify(subject, lines, reply_to):
    """Queue the email to the team. The record is already saved, so a queue problem only gets logged."""
    try:
        # No retries: the visitor is waiting for this page.
        send_public_form_notification.apply_async(
            args=(subject, "\n".join(lines), reply_to), retry=False
        )
    except Exception:
        logger.exception("Could not queue the email for a public form")


def handle_public_form(request, form_class, key, prepare=None, notification=None, **form_kwargs):
    """
    Run one public form.

    Returns (form, sent, response). `response` is a redirect after a successful save, so refreshing
    the page cannot send the form twice. `sent` is True on the page load right after that redirect.
    The template must give the form's container the id `<key>-form`.
    """
    if request.method != "POST":
        sent = request.session.get(SESSION_KEY) == key
        if sent:
            del request.session[SESSION_KEY]
        return form_class(**form_kwargs), sent, None

    form = form_class(request.POST, **form_kwargs)
    if not form.is_valid():
        return form, False, None

    if is_ratelimited(
        request, group=f"public-form-{key}", key="ip", rate=RATE, method="POST", increment=True
    ):
        form.add_error(
            None, "You have sent this form several times. Please try again in an hour, or email us."
        )
        return form, False, None

    if not form.is_spam:
        if prepare:
            prepare(form.instance)
        record = form.save()
        if notification:
            subject, lines = notification(record)
            transaction.on_commit(lambda: _notify(subject, lines, record.email))

    request.session[SESSION_KEY] = key
    return form, False, redirect(f"{request.path}#{key}-form")
