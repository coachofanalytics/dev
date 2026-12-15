from django.contrib.contenttypes.models import ContentType
from django.db.models import F

from marketplace.models import SavedItem


class SavedItemService:
    """Bookmarks for businesses, investments and jobs."""

    @staticmethod
    def _filter(user, item):
        return SavedItem.objects.filter(
            user=user,
            content_type=ContentType.objects.get_for_model(item),
            object_id=item.pk,
        )

    @classmethod
    def is_saved(cls, user, item):
        return cls._filter(user, item).exists()

    @classmethod
    def save_item(cls, user, item):
        _, created = SavedItem.objects.get_or_create(
            user=user, content_type=ContentType.objects.get_for_model(item), object_id=item.pk
        )
        if created:
            cls._count(item, 1)
        return created

    @classmethod
    def unsave_item(cls, user, item):
        deleted, _ = cls._filter(user, item).delete()
        if deleted:
            cls._count(item, -1)
        return bool(deleted)

    @staticmethod
    def _count(item, step):
        if hasattr(item, "saves"):
            rows = type(item).objects.filter(pk=item.pk)
            (rows if step > 0 else rows.filter(saves__gt=0)).update(saves=F("saves") + step)
