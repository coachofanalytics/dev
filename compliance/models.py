from django.contrib.auth.models import User
from django.db import models
from django_countries.fields import CountryField


class Jurisdiction(models.Model):
    """
    Represents a legal jurisdiction (country/state) for compliance purposes.
    Tracks tax rates, currency, and active status.
    """

    name = models.CharField(max_length=100)
    country = CountryField(unique=True)
    region = models.CharField(max_length=100, blank=True, help_text="State/Province if applicable")

    currency = models.CharField(max_length=3, default="USD")
    default_tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, help_text="Default tax rate percentage (e.g. 15.00)"
    )

    requires_kyc = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Jurisdiction"
        verbose_name_plural = "Jurisdictions"

    def __str__(self):
        return f"{self.name} ({self.country.code})"


class SanctionCheckResult(models.Model):
    """
    Store OFAC/sanctions check results for audit trail.
    """

    CHECK_STATUS_CHOICES = [
        ("clear", "Clear - No Match"),
        ("potential_match", "Potential Match"),
        ("confirmed_match", "Confirmed Match"),
        ("error", "Check Error"),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sanction_checks")
    check_date = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=CHECK_STATUS_CHOICES)
    api_response = models.JSONField(default=dict, blank=True)
    match_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Match confidence score 0-100",
    )
    sanctioned_entity_name = models.CharField(max_length=255, blank=True)
    review_notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sanction_reviews_completed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-check_date"]
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["check_date"]),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.get_status_display()} ({self.check_date.date()})"
