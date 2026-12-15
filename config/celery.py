"""
Celery Configuration for Biashara Bridges
"""

import os

from celery import Celery
from celery.schedules import crontab

# Set default Django settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Create Celery app
app = Celery("biashara_bridges")

# Load configuration from Django settings with CELERY namespace
app.config_from_object("django.conf:settings", namespace="CELERY")

# Auto-discover tasks from all installed apps
app.autodiscover_tasks()

# Periodic Tasks Schedule
app.conf.beat_schedule = {
    # Payment Tasks
    "expire-subscriptions-daily": {
        "task": "payments.tasks.expire_subscriptions_task",
        "schedule": crontab(hour=2, minute=0),  # Run at 2 AM daily
    },
    "check-pending-transactions": {
        "task": "payments.tasks.check_pending_transactions_task",
        "schedule": crontab(minute="*/30"),  # Run every 30 minutes
    },
    "cancel-old-pending-transactions": {
        "task": "payments.tasks.cancel_old_pending_transactions",
        "schedule": crontab(minute="*/15"),  # Run every 15 minutes
    },
    "reconcile-pesapal-transactions": {
        "task": "payments.tasks.reconcile_pesapal_transactions",
        "schedule": crontab(minute="*/10"),  # Run every 10 minutes
    },
    "check-expiring-subscriptions": {
        "task": "payments.tasks.check_expiring_subscriptions",
        "schedule": crontab(hour=9, minute=0),  # Run at 9 AM daily
    },
    # GDPR Tasks
    "process-scheduled-deletions": {
        "task": "gdpr.tasks.process_scheduled_deletions",
        "schedule": crontab(hour=3, minute=0),  # Run at 3 AM daily
    },
    "check-deletion-reminders": {
        "task": "gdpr.tasks.check_deletion_reminders",
        "schedule": crontab(hour=10, minute=0),  # Run at 10 AM daily
    },
    "cleanup-expired-exports": {
        "task": "gdpr.tasks.cleanup_expired_exports",
        "schedule": crontab(hour=4, minute=0),  # Run at 4 AM daily
    },
}


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    """Debug task for testing Celery"""
    print(f"Request: {self.request!r}")
