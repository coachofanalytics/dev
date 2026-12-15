"""
Background tasks for the public website.
"""

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage, send_mail


@shared_task(name="core.tasks.send_public_form_notification", ignore_result=True)
def send_public_form_notification(subject, body, reply_to):
    """Email a saved public form to the team. Replying goes to the visitor."""
    EmailMessage(
        subject=f"{settings.EMAIL_SUBJECT_PREFIX}{subject}",
        body=body,
        to=[settings.CONTACT_NOTIFICATION_EMAIL],
        reply_to=[reply_to],
    ).send()


@shared_task(name="core.tasks.send_member_email", ignore_result=True)
def send_member_email(subject, body, email):
    """Tell a member that something happened on their account."""
    send_mail(f"{subject} - Biashara Bridges", body, settings.DEFAULT_FROM_EMAIL, [email])
