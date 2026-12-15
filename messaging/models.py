from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class Conversation(models.Model):
    """
    A conversation thread between two platform users.
    Conversations are context-aware: they can optionally be linked to
    a marketplace opportunity or job to provide conversation context.
    """

    SUBJECT_MAX_LEN = 200

    participants = models.ManyToManyField(
        User, related_name="conversations", help_text="Users taking part in this conversation"
    )
    subject = models.CharField(max_length=SUBJECT_MAX_LEN, blank=True)

    # Optional context links
    related_opportunity_id = models.PositiveIntegerField(null=True, blank=True)
    related_job_id = models.PositiveIntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Soft-delete flags per participant (stored as comma-separated user IDs)
    deleted_by = models.ManyToManyField(
        User,
        related_name="deleted_conversations",
        blank=True,
        help_text="Users who have archived this conversation",
    )

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "Conversation"
        verbose_name_plural = "Conversations"

    def __str__(self):
        names = ", ".join(p.get_full_name() or p.username for p in self.participants.all())
        return f"[{self.pk}] {self.subject or 'No subject'} ({names})"

    def get_other_participant(self, user):
        """Return the other participant in a two-person conversation."""
        return self.participants.exclude(pk=user.pk).first()

    def unread_count_for(self, user):
        """Return number of unread messages for the given user."""
        return self.messages.filter(is_read=False).exclude(sender=user).count()

    def last_message(self):
        return self.messages.order_by("-sent_at").first()


class Message(models.Model):
    """
    A single message within a conversation.
    """

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sent_messages")
    body = models.TextField()
    sent_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sent_at"]
        verbose_name = "Message"
        verbose_name_plural = "Messages"

    def __str__(self):
        return f"Msg#{self.pk} from {self.sender.username} in Conv#{self.conversation_id}"

    def mark_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at"])
