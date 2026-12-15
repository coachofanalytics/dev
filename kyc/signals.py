"""
KYC Signals
Trigger automated risk assessment on document changes
"""

import logging

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .models import KYCDocument

logger = logging.getLogger(__name__)


@receiver(post_save, sender=KYCDocument)
def trigger_risk_assessment_on_document_change(sender, instance, created, **kwargs):
    """
    Trigger automated risk assessment when a document status changes.

    Runs assessment when:
    - A document is approved
    - A document is rejected
    """
    # Only trigger for status changes, not on creation
    if created:
        logger.debug(f"New document {instance.id} created, skipping auto-assessment")
        return

    # Only assess on final status changes (approved/rejected)
    if instance.status in ["approved", "rejected"]:
        try:
            from .services import RiskAssessmentService

            logger.info(
                f"Triggering risk assessment for user {instance.user.id} "
                f"after document {instance.id} {instance.status}"
            )

            # Run assessment asynchronously if Celery is available
            try:
                from .tasks import assess_user_risk_async

                assess_user_risk_async.delay(instance.user.id, "document_update")
            except ImportError:
                # Celery not available, run synchronously
                RiskAssessmentService.assess_user(instance.user, triggered_by="document_update")

        except Exception as e:
            logger.error(f"Failed to trigger risk assessment: {e}")


@receiver(pre_save, sender=KYCDocument)
def check_document_status_change(sender, instance, **kwargs):
    """
    Track document status changes for logging purposes.
    """
    if instance.pk:
        try:
            old_instance = KYCDocument.objects.get(pk=instance.pk)
            if old_instance.status != instance.status:
                logger.info(
                    f"Document {instance.id} status changing: "
                    f"{old_instance.status} -> {instance.status}"
                )
                # Store the old status for use in post_save if needed
                instance._old_status = old_instance.status
        except KYCDocument.DoesNotExist:
            pass
