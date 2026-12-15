from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Wallet


@receiver(post_save, sender=User)
def create_user_wallet(sender, instance, created, raw=False, **kwargs):
    """
    Every new member gets a wallet. The wallet is never saved from here again: the copy on the user
    object can be older than the database, and saving it would undo a payment.
    """
    if created and not raw:
        Wallet.objects.get_or_create(user=instance)
