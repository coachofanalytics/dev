from django.contrib import admin
from django.utils import timezone

from .models import Jurisdiction, SanctionCheckResult


@admin.register(Jurisdiction)
class JurisdictionAdmin(admin.ModelAdmin):
    list_display = ("name", "country", "default_tax_rate", "requires_kyc", "is_active")
    list_filter = ("is_active", "requires_kyc", "region")
    search_fields = ("name", "country", "region")


@admin.register(SanctionCheckResult)
class SanctionCheckResultAdmin(admin.ModelAdmin):
    list_display = ["user", "status", "match_score", "check_date", "reviewed_by"]
    list_filter = ["status", "check_date"]
    search_fields = ["user__username", "user__email", "sanctioned_entity_name"]
    readonly_fields = [
        "user",
        "check_date",
        "status",
        "api_response",
        "match_score",
        "sanctioned_entity_name",
    ]

    fieldsets = (
        (
            "Check Details",
            {"fields": ("user", "check_date", "status", "match_score", "sanctioned_entity_name")},
        ),
        ("API Response", {"fields": ("api_response",), "classes": ("collapse",)}),
        ("Review", {"fields": ("review_notes", "reviewed_by", "reviewed_at")}),
    )

    def save_model(self, request, obj, form, change):
        if "review_notes" in form.changed_data and not obj.reviewed_by:
            obj.reviewed_by = request.user
            obj.reviewed_at = timezone.now()
        super().save_model(request, obj, form, change)
