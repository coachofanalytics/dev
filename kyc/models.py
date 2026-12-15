"""
KYC (Know Your Customer) Models
Document verification and identity management
"""

import uuid

from django.contrib.auth import get_user_model
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone

User = get_user_model()


class KYCDocument(models.Model):
    """
    KYC Document for user identity verification.
    Supports multiple document types with file scanning and encryption.
    """

    DOCUMENT_TYPE_CHOICES = [
        ("national_id", "National ID"),
        ("passport", "Passport"),
        ("drivers_license", "Driver's License"),
        ("business_registration", "Business Registration Certificate"),
        ("tax_certificate", "Tax Registration Certificate"),
        ("proof_of_address", "Proof of Address (Utility Bill)"),
        ("bank_statement", "Bank Statement"),
        ("other", "Other Document"),
    ]

    STATUS_CHOICES = [
        ("pending", "Pending Review"),
        ("under_review", "Under Review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("expired", "Expired"),
    ]

    # Primary fields
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="kyc_documents")
    document_type = models.CharField(max_length=50, choices=DOCUMENT_TYPE_CHOICES)

    # File storage
    document_file = models.FileField(
        upload_to="kyc_documents/%Y/%m/",
        validators=[
            FileExtensionValidator(allowed_extensions=["pdf", "jpg", "jpeg", "png", "doc", "docx"])
        ],
        help_text="Allowed formats: PDF, JPG, PNG, DOC, DOCX. Max size: 10MB",
    )

    # Verification status
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")

    # Document details
    document_number = models.CharField(
        max_length=100, blank=True, help_text="Document ID or reference number (if applicable)"
    )
    issue_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    issuing_authority = models.CharField(max_length=200, blank=True)

    # Verification tracking
    verified_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_kyc_documents",
        limit_choices_to={"is_staff": True},
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_notes = models.TextField(
        blank=True, help_text="Staff notes about verification decision"
    )

    # Security
    is_scanned = models.BooleanField(
        default=False, help_text="Whether document was scanned for viruses/malware"
    )
    scan_result = models.CharField(max_length=200, blank=True)
    is_encrypted = models.BooleanField(default=False)

    # OCR Data
    ocr_data = models.JSONField(
        default=dict, blank=True, help_text="Data extracted via OCR (Name, ID, etc.)"
    )
    ocr_match_score = models.FloatField(
        default=0.0, help_text="Confidence score of OCR match against profile (0.0 - 1.0)"
    )

    # Timestamps
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name = "KYC Document"
        verbose_name_plural = "KYC Documents"
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["status", "uploaded_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} - {self.get_document_type_display()} ({self.status})"

    @property
    def is_expired(self) -> bool:
        """Check if document has expired."""
        if self.expiry_date:
            return timezone.now().date() > self.expiry_date
        return False

    @property
    def is_verified(self) -> bool:
        """Check if document is approved."""
        return self.status == "approved"

    @property
    def requires_review(self) -> bool:
        """Check if document needs review."""
        return self.status in ["pending", "under_review"]

    def approve(self, staff_user: User, notes: str = "") -> None:
        """
        Approve the KYC document and update user verification level.

        Args:
            staff_user: Staff member approving the document
            notes: Optional verification notes
        """
        self.status = "approved"
        self.verified_by = staff_user
        self.verified_at = timezone.now()
        self.verification_notes = notes
        self.save()

        # Update user's verification level
        from .models import KYCVerificationLevel

        level, created = KYCVerificationLevel.objects.get_or_create(user=self.user)

        # Mark appropriate verification based on document type
        if self.document_type in ["national_id", "passport", "drivers_license"]:
            level.identity_verified = True
        elif self.document_type == "proof_of_address":
            level.address_verified = True
        elif self.document_type == "business_registration":
            level.business_verified = True

        # Recalculate verification level and permissions
        level.update_level()

    def reject(self, staff_user: User, notes: str) -> None:
        """
        Reject the KYC document.

        Args:
            staff_user: Staff member rejecting the document
            notes: Required rejection reason
        """
        self.status = "rejected"
        self.verified_by = staff_user
        self.verified_at = timezone.now()
        self.verification_notes = notes
        self.save()

    def mark_under_review(self, staff_user: User) -> None:
        """Mark document as under review."""
        self.status = "under_review"
        self.verified_by = staff_user
        self.save()


class KYCVerificationLevel(models.Model):
    """
    User KYC verification level tracking.
    Defines what level of verification a user has completed.
    """

    LEVEL_CHOICES = [
        ("basic", "Basic - Email Verified"),
        ("standard", "Standard - ID Document Verified"),
        ("enhanced", "Enhanced - ID + Address Verified"),
        ("premium", "Premium - Full KYC Completed"),
    ]

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="kyc_level", primary_key=True
    )
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, default="basic")

    # Verification flags
    email_verified = models.BooleanField(default=False)
    phone_verified = models.BooleanField(default=False)
    identity_verified = models.BooleanField(default=False)
    address_verified = models.BooleanField(default=False)
    business_verified = models.BooleanField(default=False)

    # Limits and permissions based on KYC level
    transaction_limit_daily = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, help_text="Daily transaction limit in USD"
    )
    can_invest = models.BooleanField(default=False)
    can_receive_investment = models.BooleanField(default=False)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "KYC Verification Level"
        verbose_name_plural = "KYC Verification Levels"

    def __str__(self) -> str:
        return f"{self.user.username} - {self.get_level_display()}"

    def update_level(self) -> None:
        """Auto-update verification level based on completed verifications."""
        if (
            self.email_verified
            and self.phone_verified
            and self.identity_verified
            and self.address_verified
            and self.business_verified
        ):
            self.level = "premium"
            self.transaction_limit_daily = 100000
            self.can_invest = True
            self.can_receive_investment = True
        elif (
            self.email_verified
            and self.phone_verified
            and self.identity_verified
            and self.address_verified
        ):
            self.level = "enhanced"
            self.transaction_limit_daily = 10000
            self.can_invest = True
            self.can_receive_investment = True
        elif self.email_verified and self.identity_verified:
            self.level = "standard"
            self.transaction_limit_daily = 1000
            self.can_invest = False
            self.can_receive_investment = False
        else:
            self.level = "basic"
            self.transaction_limit_daily = 100
            self.can_invest = False
            self.can_receive_investment = False

        self.save()


class KYCRiskScore(models.Model):
    """
    Automated risk assessment for a user's KYC status.
    Calculates and stores risk scores based on validation rules.
    """

    RISK_LEVEL_CHOICES = [
        ("low", "Low Risk"),
        ("medium", "Medium Risk"),
        ("high", "High Risk"),
    ]

    ASSESSMENT_STATUS_CHOICES = [
        ("pending", "Assessment Pending"),
        ("auto_approved", "Auto-Approved"),
        ("manual_review", "Requires Manual Review"),
        ("escalated", "Escalated"),
        ("completed", "Assessment Completed"),
    ]

    # Primary fields
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="kyc_risk_score")

    # Risk assessment
    risk_level = models.CharField(max_length=10, choices=RISK_LEVEL_CHOICES, default="medium")
    total_score = models.IntegerField(
        default=0, help_text="Overall risk score 0-100 (higher = lower risk)"
    )
    assessment_status = models.CharField(
        max_length=20, choices=ASSESSMENT_STATUS_CHOICES, default="pending"
    )

    # Individual score components (each 0-100)
    document_score = models.IntegerField(
        default=0, help_text="Score for document completeness and validity"
    )
    profile_score = models.IntegerField(default=0, help_text="Score for profile completeness")
    financial_score = models.IntegerField(default=0, help_text="Score for financial background")
    consistency_score = models.IntegerField(
        default=0, help_text="Score for data consistency across documents"
    )

    # Assessment details
    issues_found = models.JSONField(
        default=list, help_text="List of issues identified during assessment"
    )
    recommendations = models.JSONField(
        default=list, help_text="Recommendations for improving risk score"
    )

    # Processing flags
    requires_manual_review = models.BooleanField(default=True)
    auto_approved = models.BooleanField(default=False)
    manually_reviewed = models.BooleanField(default=False)

    # Review tracking
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_risk_scores",
        limit_choices_to={"is_staff": True},
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True)

    # Timestamps
    assessed_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "KYC Risk Score"
        verbose_name_plural = "KYC Risk Scores"
        ordering = ["-assessed_at"]
        indexes = [
            models.Index(fields=["risk_level"]),
            models.Index(fields=["assessment_status"]),
            models.Index(fields=["requires_manual_review"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} - {self.get_risk_level_display()} ({self.total_score}/100)"

    @property
    def is_approved(self) -> bool:
        """Check if user is approved (auto or manually)."""
        return self.auto_approved or (
            self.manually_reviewed and self.assessment_status == "completed"
        )

    def mark_auto_approved(self) -> None:
        """Mark the assessment as auto-approved."""
        self.auto_approved = True
        self.requires_manual_review = False
        self.assessment_status = "auto_approved"
        self.save()

    def mark_for_manual_review(self) -> None:
        """Flag for manual review."""
        self.requires_manual_review = True
        self.assessment_status = "manual_review"
        self.save()

    def complete_manual_review(self, staff_user: User, approved: bool, notes: str = "") -> None:
        """Complete manual review of the risk assessment."""
        self.reviewed_by = staff_user
        self.reviewed_at = timezone.now()
        self.review_notes = notes
        self.manually_reviewed = True
        self.requires_manual_review = False
        self.assessment_status = "completed"

        if approved:
            self.risk_level = "low"

        self.save()


class KYCEscalation(models.Model):
    """
    Escalation tickets for high-risk KYC cases requiring additional review.
    """

    PRIORITY_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("urgent", "Urgent"),
    ]

    STATUS_CHOICES = [
        ("open", "Open"),
        ("in_progress", "In Progress"),
        ("pending_info", "Pending Information"),
        ("resolved", "Resolved"),
        ("closed", "Closed"),
    ]

    REASON_CHOICES = [
        ("high_risk_score", "High Risk Score"),
        ("document_mismatch", "Document Information Mismatch"),
        ("expired_documents", "Expired Documents"),
        ("suspicious_activity", "Suspicious Activity"),
        ("incomplete_documents", "Incomplete Documentation"),
        ("manual_flag", "Manually Flagged"),
        ("other", "Other"),
    ]

    # Primary fields
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="kyc_escalations")
    risk_score = models.ForeignKey(
        KYCRiskScore, on_delete=models.CASCADE, related_name="escalations", null=True, blank=True
    )

    # Escalation details
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="medium")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open")
    reason = models.CharField(max_length=30, choices=REASON_CHOICES)
    description = models.TextField(help_text="Detailed description of the escalation reason")

    # Assignment
    assigned_to = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_escalations",
        limit_choices_to={"is_staff": True},
    )

    # Resolution
    resolution_notes = models.TextField(blank=True)
    resolved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_escalations",
        limit_choices_to={"is_staff": True},
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "KYC Escalation"
        verbose_name_plural = "KYC Escalations"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "priority"]),
            models.Index(fields=["assigned_to", "status"]),
            models.Index(fields=["user"]),
        ]

    def __str__(self) -> str:
        return f"Escalation for {self.user.username} - {self.get_reason_display()}"

    def assign(self, staff_user: User) -> None:
        """Assign escalation to a staff member."""
        self.assigned_to = staff_user
        self.status = "in_progress"
        self.save()

    def resolve(self, staff_user: User, notes: str) -> None:
        """Resolve the escalation."""
        self.resolved_by = staff_user
        self.resolved_at = timezone.now()
        self.resolution_notes = notes
        self.status = "resolved"
        self.save()

    def close(self) -> None:
        """Close the escalation."""
        self.status = "closed"
        self.save()
