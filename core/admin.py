from django.contrib import admin

from .models import ContactMessage, NewsComment, NewsletterSubscriber, PartnerInquiry


@admin.action(description="Mark selected as handled")
def mark_handled(modeladmin, request, queryset):
    updated = queryset.update(is_handled=True)
    modeladmin.message_user(request, f"{updated} marked as handled.")


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "subject", "is_handled", "created_at")
    list_filter = ("is_handled", "subject", "created_at")
    search_fields = ("name", "email", "phone", "message")
    readonly_fields = ("created_at",)
    actions = [mark_handled]


@admin.register(PartnerInquiry)
class PartnerInquiryAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "contact_person",
        "email",
        "organization_type",
        "is_handled",
        "created_at",
    )
    list_filter = ("is_handled", "organization_type", "created_at")
    search_fields = ("organization", "contact_person", "email", "interest")
    readonly_fields = ("created_at",)
    actions = [mark_handled]


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ("email", "is_active", "created_at")
    list_filter = ("is_active", "created_at")
    search_fields = ("email",)
    readonly_fields = ("created_at",)


@admin.register(NewsComment)
class NewsCommentAdmin(admin.ModelAdmin):
    list_display = ("name", "article_slug", "comment", "is_approved", "created_at")
    list_filter = ("is_approved", "article_slug", "created_at")
    search_fields = ("name", "email", "comment")
    readonly_fields = ("created_at",)
    actions = ["approve", "hide"]

    @admin.action(description="Approve selected (show on the website)")
    def approve(self, request, queryset):
        self.message_user(request, f"{queryset.update(is_approved=True)} approved.")

    @admin.action(description="Hide selected from the website")
    def hide(self, request, queryset):
        self.message_user(request, f"{queryset.update(is_approved=False)} hidden.")
