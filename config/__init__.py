# Load the Celery app with Django, so the website queues background tasks in Redis (not only the worker).
from .celery import app as celery_app

__all__ = ("celery_app",)
