from decimal import Decimal

from django.contrib.auth.models import User
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from core.choices import INDUSTRY_CHOICES


class BusinessProfile(models.Model):
    """Extended profile for Business category users"""

    COMPANY_SIZE_CHOICES = [
        ("1-10", "1-10 employees"),
        ("11-50", "11-50 employees"),
        ("51-200", "51-200 employees"),
        ("201-500", "201-500 employees"),
        ("500+", "500+ employees"),
    ]

    FUNDING_STAGE_CHOICES = [
        ("idea", "Idea Stage"),
        ("seed", "Seed"),
        ("series_a", "Series A"),
        ("series_b", "Series B"),
        ("series_c", "Series C+"),
        ("profitable", "Profitable"),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="business_profile")
    company_name = models.CharField(max_length=255)
    industry = models.CharField(max_length=100, choices=INDUSTRY_CHOICES)
    company_size = models.CharField(max_length=20, choices=COMPANY_SIZE_CHOICES, default="1-10")
    founded_date = models.DateField(null=True, blank=True)
    investment_seeking = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, help_text="Amount seeking in USD"
    )
    equity_offered = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Equity %",
    )
    funding_stage = models.CharField(max_length=20, choices=FUNDING_STAGE_CHOICES, default="idea")
    annual_revenue = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, help_text="Annual revenue USD"
    )
    business_plan = models.FileField(upload_to="business_documents/plans/", null=True, blank=True)
    pitch_deck = models.FileField(
        upload_to="business_documents/pitch_decks/", null=True, blank=True
    )
    financial_statements = models.FileField(
        upload_to="business_documents/financials/", null=True, blank=True
    )
    profile_views = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Business Profile"
        verbose_name_plural = "Business Profiles"
        indexes = [
            models.Index(fields=["industry"]),
            models.Index(fields=["funding_stage"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self):
        return f"{self.company_name} ({self.user.username})"

    def get_absolute_url(self):
        return reverse("marketplace:business_detail", args=[self.user_id])

    def increment_views(self):
        self.profile_views += 1
        self.save(update_fields=["profile_views"])


class InvestmentOpportunity(models.Model):
    """Investment opportunities posted by businesses"""

    STATUS_CHOICES = [("open", "Open"), ("closed", "Closed"), ("funded", "Funded")]
    INVESTMENT_TYPE_CHOICES = [
        ("equity", "Equity"),
        ("debt", "Debt"),
        ("convertible", "Convertible"),
        ("revenue_share", "Revenue Share"),
    ]

    business = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="investment_opportunities"
    )
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, blank=True)
    description = models.TextField()
    amount_seeking = models.DecimalField(
        max_digits=12, decimal_places=2, help_text="Total amount seeking USD"
    )
    minimum_investment = models.DecimalField(
        max_digits=12, decimal_places=2, help_text="Min investment USD"
    )
    equity_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Equity %",
    )
    investment_type = models.CharField(
        max_length=20, choices=INVESTMENT_TYPE_CHOICES, default="equity"
    )
    industry = models.CharField(max_length=100, choices=INDUSTRY_CHOICES)
    stage = models.CharField(
        max_length=20, choices=BusinessProfile.FUNDING_STAGE_CHOICES, default="seed"
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open")
    deadline = models.DateField(null=True, blank=True)
    views = models.IntegerField(default=0)
    saves = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Investment Opportunity"
        verbose_name_plural = "Investment Opportunities"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["business"]),
            models.Index(fields=["status"]),
            models.Index(fields=["industry"]),
            models.Index(fields=["created_at"]),
            models.Index(fields=["status", "created_at"]),  # Composite for common query
        ]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("marketplace:opportunity_detail", args=[self.slug])

    @property
    def is_accepting(self):
        """Open, and the deadline has not passed."""
        return self.status == "open" and not (
            self.deadline and self.deadline < timezone.localdate()
        )

    @property
    def amount_remaining(self):
        """What is left of the round after the proposals the business has accepted."""
        taken = self.investments.filter(status__in=Investment.ACCEPTED_STATUSES).aggregate(
            total=models.Sum("amount")
        )["total"] or Decimal("0")
        return max(self.amount_seeking - taken, Decimal("0"))

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title) or "investment"
            counter = 1
            original_slug = self.slug
            while InvestmentOpportunity.objects.filter(slug=self.slug).exists():
                self.slug = f"{original_slug}-{counter}"
                counter += 1
        super().save(*args, **kwargs)

    def increment_views(self):
        self.views += 1
        self.save(update_fields=["views"])


class JobOpportunity(models.Model):
    """Job opportunities posted by businesses"""

    STATUS_CHOICES = [("open", "Open"), ("closed", "Closed"), ("filled", "Filled")]
    JOB_TYPE_CHOICES = [
        ("full_time", "Full-time"),
        ("part_time", "Part-time"),
        ("contract", "Contract"),
        ("internship", "Internship"),
        ("freelance", "Freelance"),
    ]
    EXPERIENCE_LEVEL_CHOICES = [
        ("entry", "Entry"),
        ("mid", "Mid"),
        ("senior", "Senior"),
        ("lead", "Lead"),
        ("executive", "Executive"),
    ]

    business = models.ForeignKey(User, on_delete=models.CASCADE, related_name="job_opportunities")
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, blank=True)
    description = models.TextField()
    requirements = models.TextField(help_text="Required skills")
    responsibilities = models.TextField(help_text="Job responsibilities")
    job_type = models.CharField(max_length=20, choices=JOB_TYPE_CHOICES, default="full_time")
    experience_level = models.CharField(
        max_length=20, choices=EXPERIENCE_LEVEL_CHOICES, default="mid"
    )
    location = models.CharField(max_length=255)
    remote_option = models.BooleanField(default=False)
    salary_min = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    salary_currency = models.CharField(max_length=3, default="USD")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open")
    posted_date = models.DateTimeField(auto_now_add=True)
    deadline = models.DateField(null=True, blank=True)
    views = models.IntegerField(default=0)
    applications_count = models.IntegerField(default=0)
    saves = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Job Opportunity"
        verbose_name_plural = "Job Opportunities"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["business"]),
            models.Index(fields=["status"]),
            models.Index(fields=["job_type"]),
            models.Index(fields=["created_at"]),
            models.Index(fields=["status", "created_at"]),  # Composite for common query
        ]

    def __str__(self):
        return f"{self.title}"

    def get_absolute_url(self):
        return reverse("marketplace:job_detail", args=[self.slug])

    @property
    def is_accepting(self):
        """Open, and the deadline has not passed."""
        return self.status == "open" and not (
            self.deadline and self.deadline < timezone.localdate()
        )

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title) or "job"
            counter = 1
            original_slug = self.slug
            while JobOpportunity.objects.filter(slug=self.slug).exists():
                self.slug = f"{original_slug}-{counter}"
                counter += 1
        super().save(*args, **kwargs)

    def increment_views(self):
        self.views += 1
        self.save(update_fields=["views"])


class JobApplication(models.Model):
    """Job applications submitted by individuals"""

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("reviewing", "Reviewing"),
        ("shortlisted", "Shortlisted"),
        ("interview", "Interview"),
        ("offered", "Offered"),
        ("rejected", "Rejected"),
        ("withdrawn", "Withdrawn"),
    ]

    job = models.ForeignKey(JobOpportunity, on_delete=models.CASCADE, related_name="applications")
    applicant = models.ForeignKey(User, on_delete=models.CASCADE, related_name="job_applications")
    cover_letter = models.TextField()
    resume = models.FileField(upload_to="job_applications/resumes/")
    portfolio_url = models.URLField(max_length=500, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    notes = models.TextField(blank=True)
    applied_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Job Application"
        verbose_name_plural = "Job Applications"
        ordering = ["-applied_at"]
        unique_together = ["job", "applicant"]
        indexes = [
            models.Index(fields=["job"]),
            models.Index(fields=["applicant"]),
            models.Index(fields=["status"]),
            models.Index(fields=["applied_at"]),
        ]

    def __str__(self):
        return f"{self.applicant.username} -> {self.job.title}"


class SavedItem(models.Model):
    """Generic saved items for users"""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="saved_items")
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")
    note = models.TextField(blank=True)
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Saved Item"
        verbose_name_plural = "Saved Items"
        ordering = ["-saved_at"]
        unique_together = ["user", "content_type", "object_id"]

    def __str__(self):
        return f"{self.user.username} saved {self.content_object}"


@receiver(post_save, sender=User)
def create_business_profile(sender, instance, created, **kwargs):
    """
    Automatically create a BusinessProfile when a User with 'business' category is created.
    """
    if created:
        try:
            from accounts.models import UserProfile

            user_profile = UserProfile.objects.get(user=instance)
            if user_profile.category and user_profile.category.slug == "business":
                # Create BusinessProfile with default values
                BusinessProfile.objects.get_or_create(
                    user=instance,
                    defaults={
                        "company_name": user_profile.company_name
                        or f"{instance.get_full_name() or instance.username}'s Company",
                        "industry": "Other",  # Default industry
                    },
                )
        except Exception:
            pass


class MatchHistory(models.Model):
    """
    Audit trail for business-investor matches and manual overrides.
    """

    investor = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="match_history_as_investor"
    )
    opportunity = models.ForeignKey(
        InvestmentOpportunity, on_delete=models.CASCADE, related_name="match_history"
    )
    match_score = models.DecimalField(
        max_digits=5, decimal_places=2, help_text="Calculated match score (0.00 to 1.00)"
    )
    is_manual_match = models.BooleanField(
        default=False, help_text="True if created manually by admin"
    )
    admin_notes = models.TextField(blank=True, help_text="Notes from admin if manual override")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Match History"
        verbose_name_plural = "Match Histories"
        ordering = ["-created_at"]
        unique_together = ["investor", "opportunity"]
        indexes = [
            models.Index(fields=["investor"]),
            models.Index(fields=["opportunity"]),
            models.Index(fields=["is_manual_match"]),
        ]

    def __str__(self):
        type_str = "Manual" if self.is_manual_match else "Auto"
        return f"{type_str} Match: {self.investor.username} -> {self.opportunity.title}"


class Investment(models.Model):
    """
    Formal investment commitment between an investor and a business.
    Tracks the lifecycle from commitment to funding complete.
    """

    STATUS_CHOICES = [
        ("pending_approval", "Pending Business Approval"),
        ("approved", "Approved by Business"),
        ("contract_sent", "Contract Sent"),
        ("contract_signed", "Contract Signed"),
        ("funds_deposited", "Funds Deposited"),
        ("funds_allocated", "Funds Allocated"),
        ("active", "Active Investment"),
        ("completed", "Completed/Exited"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
    ]
    # The business said yes, so the amount counts against the round
    ACCEPTED_STATUSES = [
        "approved",
        "contract_sent",
        "contract_signed",
        "funds_deposited",
        "funds_allocated",
        "active",
        "completed",
    ]

    investor = models.ForeignKey(User, on_delete=models.CASCADE, related_name="investments_made")
    business = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="investments_received"
    )
    opportunity = models.ForeignKey(
        InvestmentOpportunity, on_delete=models.CASCADE, related_name="investments"
    )

    amount = models.DecimalField(
        max_digits=12, decimal_places=2, help_text="Total investment amount USD"
    )
    equity_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Equity percentage acquired",
    )

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending_approval")
    contract_document = models.FileField(upload_to="investment_contracts/", null=True, blank=True)

    # Dates
    commitment_date = models.DateTimeField(auto_now_add=True)
    approval_date = models.DateTimeField(null=True, blank=True)
    signed_date = models.DateTimeField(null=True, blank=True)
    funded_date = models.DateTimeField(null=True, blank=True)

    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "Investment"
        verbose_name_plural = "Investments"
        ordering = ["-commitment_date"]
        indexes = [
            models.Index(fields=["investor"]),
            models.Index(fields=["business"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        return f"Investment: {self.investor.username} -> {self.business.username} (${self.amount})"


class EquityPosition(models.Model):
    """
    Tracks the equity ownership structure.
    Allows for separation of equity holding from the investment record (e.g. for BB's 3% stake).
    """

    HOLDER_TYPE_CHOICES = [
        ("investor", "Investor"),
        ("business", "Business/Founder"),
        ("platform", "Biashara Bridges"),
        ("employee", "Employee Pool"),
        ("other", "Other"),
    ]

    business = models.ForeignKey(User, on_delete=models.CASCADE, related_name="cap_table")
    holder_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="equity_positions"
    )
    holder_name = models.CharField(max_length=255, help_text="Name of holder if not a system user")

    holder_type = models.CharField(max_length=20, choices=HOLDER_TYPE_CHOICES)
    percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )

    source_investment = models.ForeignKey(
        Investment, on_delete=models.SET_NULL, null=True, blank=True, related_name="equity_issued"
    )

    is_active = models.BooleanField(default=True)
    issued_date = models.DateField(auto_now_add=True)
    vesting_end_date = models.DateField(null=True, blank=True)

    notes = models.TextField(blank=True, help_text="e.g. 'Conditional to performance'")

    class Meta:
        verbose_name = "Equity Position"
        verbose_name_plural = "Equity Positions"
        ordering = ["-percentage"]
        indexes = [
            models.Index(fields=["business"]),
            models.Index(fields=["holder_type"]),
        ]

    def __str__(self):
        return f"{self.percentage}% - {self.holder_name or self.holder_user.username} ({self.business.username})"


class ValuationSnapshot(models.Model):
    """
    Track business valuations over time for ROI projections.
    Snapshots can be manual (admin-entered) or system-calculated.
    """

    VALUATION_METHOD_CHOICES = [
        ("manual", "Manual Entry"),
        ("revenue_multiple", "Revenue Multiple"),
        ("dcf", "Discounted Cash Flow"),
        ("comparables", "Market Comparables"),
        ("other", "Other"),
    ]

    business = models.ForeignKey(User, on_delete=models.CASCADE, related_name="valuation_snapshots")
    valuation_date = models.DateField()
    valuation_amount = models.DecimalField(
        max_digits=15, decimal_places=2, help_text="Total business valuation in USD"
    )
    valuation_method = models.CharField(
        max_length=50, choices=VALUATION_METHOD_CHOICES, default="manual"
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name="valuations_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-valuation_date"]
        indexes = [
            models.Index(fields=["business", "valuation_date"]),
        ]
        unique_together = ["business", "valuation_date"]

    def __str__(self):
        return f"{self.business.username} - ${self.valuation_amount:,.2f} ({self.valuation_date})"
