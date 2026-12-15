"""
KYC Admin Configuration
"""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import KYCDocument, KYCEscalation, KYCRiskScore, KYCVerificationLevel


@admin.register(KYCDocument)
class KYCDocumentAdmin(admin.ModelAdmin):
    """Admin interface for KYC Document verification."""

    list_display = [
        "user_link",
        "document_type",
        "status_badge",
        "is_scanned",
        "uploaded_at",
        "verified_by",
        "verified_at",
        "action_buttons",
    ]
    list_filter = [
        "status",
        "document_type",
        "is_scanned",
        "uploaded_at",
        "verified_at",
    ]
    search_fields = [
        "user__username",
        "user__email",
        "document_number",
        "issuing_authority",
    ]
    readonly_fields = [
        "id",
        "uploaded_at",
        "updated_at",
        "is_scanned",
        "scan_result",
        "is_encrypted",
    ]
    fieldsets = (
        (
            "Document Information",
            {
                "fields": (
                    "id",
                    "user",
                    "document_type",
                    "document_file",
                )
            },
        ),
        (
            "Document Details",
            {
                "fields": (
                    "document_number",
                    "issue_date",
                    "expiry_date",
                    "issuing_authority",
                )
            },
        ),
        (
            "Verification",
            {
                "fields": (
                    "status",
                    "verified_by",
                    "verified_at",
                    "verification_notes",
                )
            },
        ),
        (
            "Security",
            {
                "fields": (
                    "is_scanned",
                    "scan_result",
                    "is_encrypted",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Timestamps",
            {
                "fields": (
                    "uploaded_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )
    date_hierarchy = "uploaded_at"
    actions = ["approve_documents", "reject_documents", "mark_under_review"]

    def user_link(self, obj):
        """Link to user admin page."""
        url = reverse("admin:auth_user_change", args=[obj.user.id])
        return format_html('<a href="{}">{}</a>', url, obj.user.username)

    user_link.short_description = "User"

    def status_badge(self, obj):
        """Display status with colored badge."""
        colors = {
            "pending": "warning",
            "under_review": "info",
            "approved": "success",
            "rejected": "danger",
            "expired": "secondary",
        }
        color = colors.get(obj.status, "secondary")
        return format_html('<span class="badge bg-{}">{}</span>', color, obj.get_status_display())

    status_badge.short_description = "Status"

    def action_buttons(self, obj):
        """Quick action buttons."""
        if obj.status in ["pending", "under_review"]:
            return format_html(
                '<a class="button" href="{}">Review</a>',
                reverse("admin:kyc_kycdocument_change", args=[obj.pk]),
            )
        return "-"

    action_buttons.short_description = "Actions"

    def approve_documents(self, request, queryset):
        """Bulk approve documents."""
        count = 0
        for doc in queryset.filter(status__in=["pending", "under_review"]):
            doc.approve(request.user, "Bulk approved by admin")
            count += 1
        self.message_user(request, f"Successfully approved {count} documents.")

    approve_documents.short_description = "Approve selected documents"

    def reject_documents(self, request, queryset):
        """Bulk reject documents."""
        count = 0
        for doc in queryset.filter(status__in=["pending", "under_review"]):
            doc.reject(request.user, "Bulk rejected by admin")
            count += 1
        self.message_user(request, f"Successfully rejected {count} documents.")

    reject_documents.short_description = "Reject selected documents"

    def mark_under_review(self, request, queryset):
        """Mark documents as under review."""
        count = 0
        for doc in queryset.filter(status="pending"):
            doc.mark_under_review(request.user)
            count += 1
        self.message_user(request, f"{count} documents marked as under review.")

    mark_under_review.short_description = "Mark as under review"


@admin.register(KYCVerificationLevel)
class KYCVerificationLevelAdmin(admin.ModelAdmin):
    """Admin interface for KYC Verification Levels."""

    list_display = [
        "user_link",
        "level_badge",
        "email_verified_icon",
        "phone_verified_icon",
        "identity_verified_icon",
        "address_verified_icon",
        "business_verified_icon",
        "transaction_limit_daily",
        "can_invest",
        "can_receive_investment",
    ]
    list_filter = [
        "level",
        "email_verified",
        "phone_verified",
        "identity_verified",
        "address_verified",
        "business_verified",
        "can_invest",
        "can_receive_investment",
    ]
    search_fields = [
        "user__username",
        "user__email",
    ]
    readonly_fields = [
        "created_at",
        "updated_at",
    ]
    fieldsets = (
        ("User", {"fields": ("user",)}),
        ("Verification Level", {"fields": ("level",)}),
        (
            "Verification Status",
            {
                "fields": (
                    "email_verified",
                    "phone_verified",
                    "identity_verified",
                    "address_verified",
                    "business_verified",
                )
            },
        ),
        (
            "Permissions & Limits",
            {
                "fields": (
                    "transaction_limit_daily",
                    "can_invest",
                    "can_receive_investment",
                )
            },
        ),
        (
            "Timestamps",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )
    actions = ["update_levels"]

    def user_link(self, obj):
        """Link to user admin page."""
        url = reverse("admin:auth_user_change", args=[obj.user.id])
        return format_html('<a href="{}">{}</a>', url, obj.user.username)

    user_link.short_description = "User"

    def level_badge(self, obj):
        """Display level with colored badge."""
        colors = {
            "basic": "secondary",
            "standard": "info",
            "enhanced": "primary",
            "premium": "success",
        }
        color = colors.get(obj.level, "secondary")
        return format_html('<span class="badge bg-{}">{}</span>', color, obj.get_level_display())

    level_badge.short_description = "Level"

    def _verification_icon(self, verified):
        """Helper to display verification status."""
        if verified:
            return format_html('<span style="color: green;">✓</span>')
        return format_html('<span style="color: red;">✗</span>')

    def email_verified_icon(self, obj):
        return self._verification_icon(obj.email_verified)

    email_verified_icon.short_description = "Email"

    def phone_verified_icon(self, obj):
        return self._verification_icon(obj.phone_verified)

    phone_verified_icon.short_description = "Phone"

    def identity_verified_icon(self, obj):
        return self._verification_icon(obj.identity_verified)

    identity_verified_icon.short_description = "ID"

    def address_verified_icon(self, obj):
        return self._verification_icon(obj.address_verified)

    address_verified_icon.short_description = "Address"

    def business_verified_icon(self, obj):
        return self._verification_icon(obj.business_verified)

    business_verified_icon.short_description = "Business"

    def update_levels(self, request, queryset):
        """Recalculate verification levels."""
        for level in queryset:
            level.update_level()
        self.message_user(request, "Verification levels updated.")

    update_levels.short_description = "Recalculate verification levels"


@admin.register(KYCRiskScore)
class KYCRiskScoreAdmin(admin.ModelAdmin):
    """Admin interface for KYC Risk Scores."""

    list_display = [
        "user_link",
        "risk_level_badge",
        "total_score",
        "assessment_status_badge",
        "requires_manual_review",
        "auto_approved",
        "assessed_at",
        "action_buttons",
    ]
    list_filter = [
        "risk_level",
        "assessment_status",
        "requires_manual_review",
        "auto_approved",
        "manually_reviewed",
        "assessed_at",
    ]
    search_fields = [
        "user__username",
        "user__email",
    ]
    readonly_fields = [
        "id",
        "total_score",
        "document_score",
        "profile_score",
        "financial_score",
        "consistency_score",
        "issues_found",
        "recommendations",
        "assessed_at",
        "created_at",
    ]
    fieldsets = (
        (
            "User",
            {
                "fields": (
                    "id",
                    "user",
                )
            },
        ),
        (
            "Risk Assessment",
            {
                "fields": (
                    "risk_level",
                    "total_score",
                    "assessment_status",
                )
            },
        ),
        (
            "Score Breakdown",
            {
                "fields": (
                    "document_score",
                    "profile_score",
                    "financial_score",
                    "consistency_score",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Assessment Details",
            {
                "fields": (
                    "issues_found",
                    "recommendations",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Processing",
            {
                "fields": (
                    "requires_manual_review",
                    "auto_approved",
                    "manually_reviewed",
                )
            },
        ),
        (
            "Review",
            {
                "fields": (
                    "reviewed_by",
                    "reviewed_at",
                    "review_notes",
                )
            },
        ),
        (
            "Timestamps",
            {
                "fields": (
                    "assessed_at",
                    "created_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )
    date_hierarchy = "assessed_at"
    actions = ["reassess_users", "approve_users", "require_manual_review"]

    def user_link(self, obj):
        """Link to user admin page."""
        url = reverse("admin:auth_user_change", args=[obj.user.id])
        return format_html('<a href="{}">{}</a>', url, obj.user.username)

    user_link.short_description = "User"

    def risk_level_badge(self, obj):
        """Display risk level with colored badge."""
        colors = {
            "low": "success",
            "medium": "warning",
            "high": "danger",
        }
        color = colors.get(obj.risk_level, "secondary")
        return format_html(
            '<span class="badge bg-{}">{}</span>', color, obj.get_risk_level_display()
        )

    risk_level_badge.short_description = "Risk Level"

    def assessment_status_badge(self, obj):
        """Display assessment status with badge."""
        colors = {
            "pending": "secondary",
            "auto_approved": "success",
            "manual_review": "warning",
            "escalated": "danger",
            "completed": "info",
        }
        color = colors.get(obj.assessment_status, "secondary")
        return format_html(
            '<span class="badge bg-{}">{}</span>', color, obj.get_assessment_status_display()
        )

    assessment_status_badge.short_description = "Status"

    def action_buttons(self, obj):
        """Quick action buttons."""
        if obj.requires_manual_review and not obj.manually_reviewed:
            return format_html(
                '<a class="button" href="{}">Review</a>',
                reverse("admin:kyc_kycriskscore_change", args=[obj.pk]),
            )
        return "-"

    action_buttons.short_description = "Actions"

    def reassess_users(self, request, queryset):
        """Trigger reassessment for selected users."""
        from .services import RiskAssessmentService

        count = 0
        for risk_score in queryset:
            RiskAssessmentService.assess_user(risk_score.user, triggered_by="admin_bulk")
            count += 1
        self.message_user(request, f"Reassessed {count} users.")

    reassess_users.short_description = "Reassess selected users"

    def approve_users(self, request, queryset):
        """Approve selected users."""
        count = 0
        for risk_score in queryset.filter(requires_manual_review=True, manually_reviewed=False):
            risk_score.complete_manual_review(
                request.user, approved=True, notes="Bulk approved by admin"
            )
            count += 1
        self.message_user(request, f"Approved {count} users.")

    approve_users.short_description = "Approve selected users"

    def require_manual_review(self, request, queryset):
        """Flag for manual review."""
        count = queryset.update(requires_manual_review=True, assessment_status="manual_review")
        self.message_user(request, f"Flagged {count} users for manual review.")

    require_manual_review.short_description = "Flag for manual review"


@admin.register(KYCEscalation)
class KYCEscalationAdmin(admin.ModelAdmin):
    """Admin interface for KYC Escalations."""

    list_display = [
        "id_short",
        "user_link",
        "priority_badge",
        "status_badge",
        "reason",
        "assigned_to",
        "created_at",
        "action_buttons",
    ]
    list_filter = [
        "status",
        "priority",
        "reason",
        "created_at",
        "assigned_to",
    ]
    search_fields = [
        "user__username",
        "user__email",
        "description",
        "resolution_notes",
    ]
    readonly_fields = [
        "id",
        "created_at",
        "updated_at",
        "resolved_at",
    ]
    fieldsets = (
        (
            "Escalation",
            {
                "fields": (
                    "id",
                    "user",
                    "risk_score",
                )
            },
        ),
        (
            "Details",
            {
                "fields": (
                    "priority",
                    "status",
                    "reason",
                    "description",
                )
            },
        ),
        ("Assignment", {"fields": ("assigned_to",)}),
        (
            "Resolution",
            {
                "fields": (
                    "resolution_notes",
                    "resolved_by",
                    "resolved_at",
                )
            },
        ),
        (
            "Timestamps",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
                "classes": ("collapse",),
            },
        ),
    )
    date_hierarchy = "created_at"
    actions = ["assign_to_me", "mark_resolved", "close_escalations"]

    def id_short(self, obj):
        """Short ID display."""
        return str(obj.id)[:8]

    id_short.short_description = "ID"

    def user_link(self, obj):
        """Link to user admin page."""
        url = reverse("admin:auth_user_change", args=[obj.user.id])
        return format_html('<a href="{}">{}</a>', url, obj.user.username)

    user_link.short_description = "User"

    def priority_badge(self, obj):
        """Display priority with colored badge."""
        colors = {
            "low": "secondary",
            "medium": "info",
            "high": "warning",
            "urgent": "danger",
        }
        color = colors.get(obj.priority, "secondary")
        return format_html('<span class="badge bg-{}">{}</span>', color, obj.get_priority_display())

    priority_badge.short_description = "Priority"

    def status_badge(self, obj):
        """Display status with colored badge."""
        colors = {
            "open": "warning",
            "in_progress": "info",
            "pending_info": "secondary",
            "resolved": "success",
            "closed": "dark",
        }
        color = colors.get(obj.status, "secondary")
        return format_html('<span class="badge bg-{}">{}</span>', color, obj.get_status_display())

    status_badge.short_description = "Status"

    def action_buttons(self, obj):
        """Quick action buttons."""
        if obj.status in ["open", "in_progress", "pending_info"]:
            return format_html(
                '<a class="button" href="{}">Manage</a>',
                reverse("admin:kyc_kycescalation_change", args=[obj.pk]),
            )
        return "-"

    action_buttons.short_description = "Actions"

    def assign_to_me(self, request, queryset):
        """Assign selected escalations to current user."""
        count = 0
        for escalation in queryset.filter(status__in=["open", "in_progress", "pending_info"]):
            escalation.assign(request.user)
            count += 1
        self.message_user(request, f"Assigned {count} escalations to you.")

    assign_to_me.short_description = "Assign to me"

    def mark_resolved(self, request, queryset):
        """Mark selected escalations as resolved."""
        count = 0
        for escalation in queryset.filter(status__in=["open", "in_progress", "pending_info"]):
            escalation.resolve(request.user, "Bulk resolved by admin")
            count += 1
        self.message_user(request, f"Resolved {count} escalations.")

    mark_resolved.short_description = "Mark as resolved"

    def close_escalations(self, request, queryset):
        """Close resolved escalations."""
        count = queryset.filter(status="resolved").update(status="closed")
        self.message_user(request, f"Closed {count} escalations.")

    close_escalations.short_description = "Close resolved escalations"
