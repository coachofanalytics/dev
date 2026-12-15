from django.contrib import admin

from .models import Conversation, Message


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    readonly_fields = ("sender", "body", "sent_at", "is_read", "read_at")
    can_delete = False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("pk", "subject", "participant_list", "created_at", "updated_at")
    list_filter = ("created_at",)
    search_fields = ("subject", "participants__username")
    inlines = [MessageInline]
    filter_horizontal = ("participants", "deleted_by")

    def participant_list(self, obj):
        return ", ".join(p.username for p in obj.participants.all())

    participant_list.short_description = "Participants"


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("pk", "sender", "conversation", "sent_at", "is_read")
    list_filter = ("is_read", "sent_at")
    search_fields = ("sender__username", "body")
    readonly_fields = ("sent_at", "read_at")
