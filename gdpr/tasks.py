"""
Celery Tasks for GDPR App

Handles asynchronous processing of:
- Data export requests (Article 15)
- Data deletion requests (Article 17)
- Consent management notifications
"""

import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

logger = logging.getLogger(__name__)


# ============================================================================
# DATA EXPORT TASKS
# ============================================================================


@shared_task(name="gdpr.tasks.process_data_export")
def process_data_export(request_id: str):
    """
    Process a data export request asynchronously.

    Args:
        request_id: UUID of the DataExportRequest
    """
    try:
        from gdpr.services.data_export_service import DataExportService

        logger.info(f"Processing data export request {request_id}")

        result = DataExportService.process_export_request(request_id)

        if result:
            # Send notification email
            send_export_ready_notification.delay(request_id)
            logger.info(f"Data export {request_id} completed successfully")
        else:
            logger.error(f"Data export {request_id} failed")

        return {"success": result, "request_id": request_id}

    except Exception as e:
        logger.error(f"Error processing data export {request_id}: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="gdpr.tasks.send_export_ready_notification")
def send_export_ready_notification(request_id: str):
    """
    Send notification when data export is ready for download.

    Args:
        request_id: UUID of the DataExportRequest
    """
    try:
        from gdpr.models import DataExportRequest

        request = DataExportRequest.objects.get(id=request_id)
        user = request.user

        subject = "Your Data Export is Ready"
        message = f"""
Dear {user.first_name or user.username},

Your data export request has been processed and is now ready for download.

Request ID: {request_id}
Format: {request.export_format.upper()}
Completed: {request.completed_at.strftime('%Y-%m-%d %H:%M:%S') if request.completed_at else 'N/A'}

Please log in to your account to download your data. The export will be available for 7 days.

This export is provided in accordance with GDPR Article 15 (Right of access) and Article 20 (Right to data portability).

Best regards,
The Biashara Bridges Team
        """

        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )

        logger.info(f"Sent export ready notification to {user.email}")
        return {"success": True}

    except DataExportRequest.DoesNotExist:
        logger.error(f"Export request {request_id} not found")
        return {"success": False, "message": "Request not found"}
    except Exception as e:
        logger.error(f"Error sending export notification: {str(e)}")
        return {"success": False, "message": str(e)}


# ============================================================================
# DATA DELETION TASKS
# ============================================================================


@shared_task(name="gdpr.tasks.process_data_deletion")
def process_data_deletion(request_id: str):
    """
    Process a data deletion request after grace period.

    Args:
        request_id: UUID of the DataDeletionRequest
    """
    try:
        from gdpr.services.data_deletion_service import DataDeletionService

        logger.info(f"Processing data deletion request {request_id}")

        result = DataDeletionService.process_deletion_request(request_id)

        if result:
            logger.info(f"Data deletion {request_id} completed successfully")
        else:
            logger.error(f"Data deletion {request_id} failed")

        return {"success": result, "request_id": request_id}

    except Exception as e:
        logger.error(f"Error processing data deletion {request_id}: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="gdpr.tasks.process_scheduled_deletions")
def process_scheduled_deletions():
    """
    Process all scheduled deletions whose grace period has ended.
    Runs daily at 3 AM.
    """
    try:
        from gdpr.services.data_deletion_service import DataDeletionService

        logger.info("Processing scheduled data deletions...")

        results = DataDeletionService.process_scheduled_deletions()

        logger.info(f"Processed {results['success']}/{results['total']} scheduled deletions")

        return results

    except Exception as e:
        logger.error(f"Error processing scheduled deletions: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="gdpr.tasks.send_deletion_scheduled_notification")
def send_deletion_scheduled_notification(request_id: str):
    """
    Send notification when deletion is scheduled.

    Args:
        request_id: UUID of the DataDeletionRequest
    """
    try:
        from gdpr.models import DataDeletionRequest

        request = DataDeletionRequest.objects.get(id=request_id)
        user = request.user

        if not user:
            logger.warning(f"User not found for deletion request {request_id}")
            return {"success": False, "message": "User not found"}

        subject = "Account Deletion Scheduled"
        message = f"""
Dear {user.first_name or user.username},

Your account deletion request has been received and scheduled.

Request ID: {request_id}
Grace Period Ends: {request.grace_period_end.strftime('%Y-%m-%d %H:%M:%S') if request.grace_period_end else 'N/A'}
Scheduled Deletion: {request.scheduled_deletion_at.strftime('%Y-%m-%d %H:%M:%S') if request.scheduled_deletion_at else 'N/A'}

IMPORTANT: You have 30 days to cancel this request. After this period, your account and all associated data will be permanently deleted.

To cancel this request, please log in to your account and visit the Privacy settings page.

This deletion is provided in accordance with GDPR Article 17 (Right to erasure / Right to be forgotten).

Best regards,
The Biashara Bridges Team
        """

        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )

        logger.info(f"Sent deletion scheduled notification to {user.email}")
        return {"success": True}

    except DataDeletionRequest.DoesNotExist:
        logger.error(f"Deletion request {request_id} not found")
        return {"success": False, "message": "Request not found"}
    except Exception as e:
        logger.error(f"Error sending deletion notification: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="gdpr.tasks.send_deletion_reminder")
def send_deletion_reminder(request_id: str):
    """
    Send reminder before deletion is processed (7 days before).

    Args:
        request_id: UUID of the DataDeletionRequest
    """
    try:
        from gdpr.models import DataDeletionRequest

        request = DataDeletionRequest.objects.get(id=request_id)
        user = request.user

        if not user:
            return {"success": False, "message": "User not found"}

        subject = "Account Deletion Reminder - 7 Days Left"
        message = f"""
Dear {user.first_name or user.username},

This is a reminder that your account deletion is scheduled to proceed in 7 days.

Request ID: {request_id}
Scheduled Deletion: {request.scheduled_deletion_at.strftime('%Y-%m-%d %H:%M:%S') if request.scheduled_deletion_at else 'N/A'}

If you wish to keep your account, please log in and cancel the deletion request before the scheduled date.

After deletion, your account and all associated data will be permanently removed and cannot be recovered.

Best regards,
The Biashara Bridges Team
        """

        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )

        logger.info(f"Sent deletion reminder to {user.email}")
        return {"success": True}

    except DataDeletionRequest.DoesNotExist:
        logger.error(f"Deletion request {request_id} not found")
        return {"success": False, "message": "Request not found"}
    except Exception as e:
        logger.error(f"Error sending deletion reminder: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="gdpr.tasks.check_deletion_reminders")
def check_deletion_reminders():
    """
    Check for deletions happening in 7 days and send reminders.
    Runs daily.
    """
    try:
        from datetime import timedelta

        from gdpr.models import DataDeletionRequest

        reminder_date = timezone.now() + timedelta(days=7)

        # Get deletions scheduled for 7 days from now (within a 1-day window)
        requests = DataDeletionRequest.objects.filter(
            status="grace_period", scheduled_deletion_at__date=reminder_date.date()
        )

        count = 0
        for request in requests:
            send_deletion_reminder.delay(str(request.id))
            count += 1

        logger.info(f"Queued {count} deletion reminders")
        return {"success": True, "reminders_queued": count}

    except Exception as e:
        logger.error(f"Error checking deletion reminders: {str(e)}")
        return {"success": False, "message": str(e)}


# ============================================================================
# CONSENT MANAGEMENT TASKS
# ============================================================================


@shared_task(name="gdpr.tasks.send_consent_update_notification")
def send_consent_update_notification(user_id: int, consent_type: str, is_given: bool):
    """
    Send notification when consent preferences are updated.

    Args:
        user_id: User ID
        consent_type: Type of consent updated
        is_given: Whether consent was given or withdrawn
    """
    try:
        from django.contrib.auth.models import User

        user = User.objects.get(id=user_id)

        action = "given" if is_given else "withdrawn"
        subject = f"Consent Preferences Updated - {consent_type}"
        message = f"""
Dear {user.first_name or user.username},

Your consent preferences have been updated.

Consent Type: {consent_type}
Action: Consent {action}
Updated: {timezone.now().strftime('%Y-%m-%d %H:%M:%S')}

If you did not make this change, please contact our support team immediately.

Best regards,
The Biashara Bridges Team
        """

        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )

        logger.info(f"Sent consent update notification to {user.email}")
        return {"success": True}

    except User.DoesNotExist:
        logger.error(f"User {user_id} not found for consent notification")
        return {"success": False, "message": "User not found"}
    except Exception as e:
        logger.error(f"Error sending consent notification: {str(e)}")
        return {"success": False, "message": str(e)}


# ============================================================================
# CLEANUP TASKS
# ============================================================================


@shared_task(name="gdpr.tasks.cleanup_expired_exports")
def cleanup_expired_exports():
    """
    Clean up expired data export files (older than 7 days).
    Runs daily.
    """
    try:
        from datetime import timedelta

        from gdpr.models import DataExportRequest

        expiry_date = timezone.now() - timedelta(days=7)

        expired_exports = DataExportRequest.objects.filter(
            status="completed", completed_at__lt=expiry_date
        )

        count = 0
        for export in expired_exports:
            # In production, delete the actual file from storage
            # For now, just mark as expired
            export.status = "expired"
            export.save()
            count += 1

        logger.info(f"Cleaned up {count} expired export requests")
        return {"success": True, "exports_cleaned": count}

    except Exception as e:
        logger.error(f"Error cleaning up expired exports: {str(e)}")
        return {"success": False, "message": str(e)}
