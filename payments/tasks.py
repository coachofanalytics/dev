"""
Celery Tasks for Payments App
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone

from .models import Transaction, UserSubscription
from .services.retry_service import PaymentRetryService
from .services.subscription_service import SubscriptionService

logger = logging.getLogger(__name__)


@shared_task(name="payments.tasks.retry_failed_payment")
def retry_failed_payment(transaction_id: int):
    """
    Retry a failed payment transaction.

    Args:
        transaction_id: ID of the transaction to retry
    """
    try:
        transaction = Transaction.objects.get(id=transaction_id)
        logger.info(f"Retrying transaction {transaction.transaction_id}")

        result = PaymentRetryService.retry_transaction(transaction)

        if result["success"]:
            logger.info(f"Transaction {transaction.transaction_id} retry successful")
        else:
            logger.warning(
                f"Transaction {transaction.transaction_id} retry failed: {result['message']}"
            )

            # Schedule next retry if eligible
            if result.get("will_retry_again"):
                next_retry_time = PaymentRetryService.get_next_retry_time(transaction)
                if next_retry_time:
                    # Schedule task for next retry
                    retry_failed_payment.apply_async(args=[transaction_id], eta=next_retry_time)
                    logger.info(f"Scheduled next retry for {next_retry_time}")

        return result

    except Transaction.DoesNotExist:
        logger.error(f"Transaction {transaction_id} not found")
        return {"success": False, "message": "Transaction not found"}
    except Exception as e:
        logger.error(f"Error retrying transaction {transaction_id}: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.check_pending_transactions_task")
def check_pending_transactions_task():
    """
    Check for pending transactions that need retry.
    This task runs periodically (every 30 minutes).
    """
    try:
        logger.info("Checking for transactions to retry...")

        transactions_to_retry = PaymentRetryService.get_transactions_to_retry()

        logger.info(f"Found {len(transactions_to_retry)} transactions to retry")

        for transaction in transactions_to_retry:
            # Queue retry task
            retry_failed_payment.delay(transaction.id)
            logger.info(f"Queued retry for transaction {transaction.transaction_id}")

        return {"success": True, "transactions_queued": len(transactions_to_retry)}

    except Exception as e:
        logger.error(f"Error checking pending transactions: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.expire_subscriptions_task")
def expire_subscriptions_task():
    """
    Expire subscriptions that have passed their end date.
    This task runs daily at 2 AM.
    """
    try:
        logger.info("Checking for subscriptions to expire...")

        # Get active subscriptions past their end date
        expired_subscriptions = UserSubscription.objects.filter(
            status="active", end_date__lt=timezone.now()
        )

        count = 0
        for subscription in expired_subscriptions:
            if SubscriptionService.expire_subscription(subscription):
                count += 1
                logger.info(
                    f"Expired subscription {subscription.id} for user {subscription.user.username}"
                )

        logger.info(f"Expired {count} subscriptions")

        return {"success": True, "subscriptions_expired": count}

    except Exception as e:
        logger.error(f"Error expiring subscriptions: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.cancel_old_pending_transactions")
def cancel_old_pending_transactions():
    """
    Cancel pending transactions older than the timeout period.
    """
    try:
        from django.conf import settings

        timeout_seconds = getattr(settings, "TRANSACTION_TIMEOUT_SECONDS", 300)
        cutoff_time = timezone.now() - timedelta(seconds=timeout_seconds)

        # Pesapal orders are excluded: a customer can take longer than the
        # timeout to pay, and IPNs can arrive late. They are verified with
        # Pesapal and expired by reconcile_pesapal_transactions instead.
        old_pending = Transaction.objects.filter(
            status="pending", created_at__lt=cutoff_time
        ).exclude(payment_gateway="pesapal")

        count = old_pending.update(status="cancelled")
        logger.info(f"Cancelled {count} old pending transactions")

        return {"success": True, "transactions_cancelled": count}

    except Exception as e:
        logger.error(f"Error cancelling old transactions: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.reconcile_pesapal_transactions")
def reconcile_pesapal_transactions():
    """
    Re-verify pending Pesapal orders directly with Pesapal (covers IPNs that
    never arrive), expire unpaid ones, and finish subscription settlement.
    """
    from .services.pesapal_flow import reconcile_pending

    try:
        summary = reconcile_pending()
        logger.info(f"Pesapal reconciliation: {summary}")
        return {"success": True, **summary}
    except Exception as e:
        logger.error(f"Pesapal reconciliation failed: {str(e)}")
        return {"success": False, "message": str(e)}


# ============================================================================
# NOTIFICATION TASKS
# ============================================================================


@shared_task(name="payments.tasks.send_payment_notification")
def send_payment_notification(user_id: int, transaction_id: int, notification_type: str):
    """
    Send payment notification email to user.

    Args:
        user_id: User ID to send notification to
        transaction_id: Transaction ID for the notification
        notification_type: Type of notification (success, failed, refund)
    """
    try:
        from django.contrib.auth.models import User

        user = User.objects.get(id=user_id)
        transaction = Transaction.objects.get(id=transaction_id)

        subject_map = {
            "success": f"Payment Successful - {transaction.transaction_id}",
            "failed": f"Payment Failed - {transaction.transaction_id}",
            "refund": f"Refund Processed - {transaction.transaction_id}",
        }

        template_map = {
            "success": "payments/emails/payment_success.html",
            "failed": "payments/emails/payment_failed.html",
            "refund": "payments/emails/payment_refund.html",
        }

        subject = subject_map.get(notification_type, "Payment Notification")
        template = template_map.get(notification_type, "payments/emails/payment_notification.html")

        context = {
            "user": user,
            "transaction": transaction,
            "amount": transaction.amount,
            "currency": transaction.currency,
            "transaction_id": transaction.transaction_id,
            "site_name": getattr(settings, "SITE_NAME", "Biashara Bridges"),
        }

        try:
            html_message = render_to_string(template, context)
        except Exception:
            # Fallback if template doesn't exist
            html_message = f"""
            <p>Dear {user.first_name or user.username},</p>
            <p>Your {notification_type} notification for transaction {transaction.transaction_id}.</p>
            <p>Amount: {transaction.currency} {transaction.amount}</p>
            <p>Status: {transaction.status}</p>
            """

        send_mail(
            subject=subject,
            message=f"Transaction {transaction.transaction_id} - {notification_type}",
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            html_message=html_message,
            fail_silently=True,
        )

        logger.info(
            f"Sent {notification_type} notification to {user.email} for transaction {transaction_id}"
        )
        return {"success": True, "notification_type": notification_type}

    except User.DoesNotExist:
        logger.error(f"User {user_id} not found for notification")
        return {"success": False, "message": "User not found"}
    except Transaction.DoesNotExist:
        logger.error(f"Transaction {transaction_id} not found for notification")
        return {"success": False, "message": "Transaction not found"}
    except Exception as e:
        logger.error(f"Error sending payment notification: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.send_deposit_confirmation")
def send_deposit_confirmation(user_id: int, amount: str, currency: str, transaction_id: str):
    """
    Send deposit confirmation email to user.

    Args:
        user_id: User ID
        amount: Deposit amount
        currency: Currency code
        transaction_id: Transaction ID
    """
    try:
        from django.contrib.auth.models import User

        user = User.objects.get(id=user_id)

        subject = f"Deposit Confirmed - {currency} {amount}"
        message = f"""
Dear {user.first_name or user.username},

Your deposit has been confirmed and credited to your wallet.

Amount: {currency} {amount}
Transaction ID: {transaction_id}
Date: {timezone.now().strftime('%Y-%m-%d %H:%M:%S')}

Thank you for using Biashara Bridges.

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

        logger.info(f"Sent deposit confirmation to {user.email}")
        return {"success": True}

    except User.DoesNotExist:
        logger.error(f"User {user_id} not found for deposit confirmation")
        return {"success": False, "message": "User not found"}
    except Exception as e:
        logger.error(f"Error sending deposit confirmation: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.send_subscription_notification")
def send_subscription_notification(user_id: int, subscription_id: int, notification_type: str):
    """
    Send subscription notification email.

    Args:
        user_id: User ID
        subscription_id: Subscription ID
        notification_type: Type (activated, expiring, expired, renewed)
    """
    try:
        from django.contrib.auth.models import User

        user = User.objects.get(id=user_id)
        subscription = UserSubscription.objects.get(id=subscription_id)

        subject_map = {
            "activated": f"Subscription Activated - {subscription.plan.name}",
            "expiring": f"Subscription Expiring Soon - {subscription.plan.name}",
            "expired": f"Subscription Expired - {subscription.plan.name}",
            "renewed": f"Subscription Renewed - {subscription.plan.name}",
        }

        subject = subject_map.get(notification_type, "Subscription Notification")

        if notification_type == "expiring":
            days_left = subscription.days_remaining()
            message = f"""
Dear {user.first_name or user.username},

Your subscription to {subscription.plan.name} is expiring in {days_left} days.

End Date: {subscription.end_date.strftime('%Y-%m-%d')}

Please renew your subscription to continue enjoying our services.

Best regards,
The Biashara Bridges Team
            """
        elif notification_type == "expired":
            message = f"""
Dear {user.first_name or user.username},

Your subscription to {subscription.plan.name} has expired.

To continue accessing premium features, please renew your subscription.

Best regards,
The Biashara Bridges Team
            """
        else:
            message = f"""
Dear {user.first_name or user.username},

Your subscription to {subscription.plan.name} has been {notification_type}.

Plan: {subscription.plan.name}
Status: {subscription.status}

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

        logger.info(f"Sent {notification_type} subscription notification to {user.email}")
        return {"success": True, "notification_type": notification_type}

    except User.DoesNotExist:
        logger.error(f"User {user_id} not found for subscription notification")
        return {"success": False, "message": "User not found"}
    except UserSubscription.DoesNotExist:
        logger.error(f"Subscription {subscription_id} not found for notification")
        return {"success": False, "message": "Subscription not found"}
    except Exception as e:
        logger.error(f"Error sending subscription notification: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.check_expiring_subscriptions")
def check_expiring_subscriptions():
    """
    Check for subscriptions expiring in the next 7 days and send reminders.
    Runs daily.
    """
    try:
        expiring_soon = timezone.now() + timedelta(days=7)

        subscriptions = UserSubscription.objects.filter(
            status="active", end_date__lte=expiring_soon, end_date__gt=timezone.now()
        )

        count = 0
        for subscription in subscriptions:
            # Queue notification task
            send_subscription_notification.delay(subscription.user.id, subscription.id, "expiring")
            count += 1

        logger.info(f"Queued {count} expiring subscription notifications")
        return {"success": True, "notifications_queued": count}

    except Exception as e:
        logger.error(f"Error checking expiring subscriptions: {str(e)}")
        return {"success": False, "message": str(e)}


@shared_task(name="payments.tasks.send_low_balance_alert")
def send_low_balance_alert(user_id: int, current_balance: str, threshold: str):
    """
    Send low balance alert to user.

    Args:
        user_id: User ID
        current_balance: Current wallet balance
        threshold: Threshold that triggered the alert
    """
    try:
        from django.contrib.auth.models import User

        user = User.objects.get(id=user_id)

        subject = "Low Wallet Balance Alert"
        message = f"""
Dear {user.first_name or user.username},

Your wallet balance is running low.

Current Balance: USD {current_balance}
Alert Threshold: USD {threshold}

Consider topping up your wallet to avoid service interruptions.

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

        logger.info(f"Sent low balance alert to {user.email}")
        return {"success": True}

    except User.DoesNotExist:
        logger.error(f"User {user_id} not found for low balance alert")
        return {"success": False, "message": "User not found"}
    except Exception as e:
        logger.error(f"Error sending low balance alert: {str(e)}")
        return {"success": False, "message": str(e)}
