from datetime import timedelta
from django.conf import settings
from django.contrib.auth.models import  Group
from django.db import models
from django.utils import timezone
# from django_countries.fields import CountryField
from django.core.exceptions import ValidationError
# from django.db import models
from django.contrib.auth.models import AbstractUser, Group
from accounts.choices import CategoryChoices, SubCategoryChoices
from django_countries.fields import CountryField 
from decimal import Decimal
from decimal import Decimal
from django.core.validators import MinValueValidator
from django.conf import settings
# from django.db import models
from django.core.exceptions import ValidationError
non_negative_amount = MinValueValidator(Decimal("0.00"))
from django.db import models
from django.utils import timezone
def validate_resume_size(file):
    maximum_size = 5 * 1024 * 1024  # 5 MB
    if file.size > maximum_size:
        raise ValidationError("The resume file must not exceed 5 MB.")


class UserGroups(Group):
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=True)
    users = models.ManyToManyField(
        'CustomerUser',
        related_name='user_groups',
        blank=True
    )

    class Meta:
        verbose_name_plural = "User Groups"


class CustomerUser(AbstractUser):
    class GenderChoices(models.TextChoices):
        MALE = "male", "Male"
        FEMALE = "female", "Female"
        OTHER = "other", "Other"
        PREFER_NOT_TO_SAY = "prefer_not_to_say", "Prefer not to say"

    def get_category_display_name(self):
        return dict(CategoryChoices.choices).get(self.category, 'Unknown')

    def get_subcategory_display_name(self):
        return dict(SubCategoryChoices.choices).get(self.sub_category, 'Unknown')

    id = models.AutoField(primary_key=True)
    first_name = models.CharField(max_length=255)
    last_name = models.CharField(max_length=255)
    date_joined = models.DateTimeField(default=timezone.now)
    email = models.CharField(max_length=255)
    
    gender = models.CharField(
        max_length=30,
        choices=GenderChoices.choices,
        blank=True,
        null=True,
    )
    
    phone = models.CharField(default="90001", max_length=255)
    address = models.CharField(blank=True, null=True, max_length=255)
    city = models.CharField(blank=True, null=True, max_length=255)
    state = models.CharField(blank=True, null=True, max_length=255)
    zipcode = models.CharField(blank=True, null=True, max_length=255)
    country = CountryField(blank=True, null=True)

    category = models.IntegerField(
        choices=CategoryChoices.choices,
        default=999
    )

    sub_category = models.IntegerField(
        choices=SubCategoryChoices.choices,
        blank=True,
        null=True
    )

    is_admin = models.BooleanField("Is admin", default=False)
    is_staff = models.BooleanField("Is employee", default=False)
    is_client = models.BooleanField("Is Client", default=False)
    is_applicant = models.BooleanField("Is applicant", default=False)
    is_employee_contract_signed = models.BooleanField(default=False)
    resume_file = models.FileField(upload_to="resumes/doc/", blank=True, null=True, validators=[validate_resume_size])

    class Meta:
        ordering = ["-date_joined"]
        verbose_name_plural = "Users"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def is_recent(self):
        return self.date_joined >= timezone.now() - timedelta(days=365)

    @property
    def days_since_joined(self):
        return (timezone.now().date() - self.date_joined.date()).days


class PaymentHistory(models.Model):
    class Provider(models.TextChoices):
        STRIPE = "stripe", "Stripe"
        PAYPAL = "paypal", "PayPal"
        MPESA = "mpesa", "M-Pesa"
        CASHAPP = "cashapp", "Cash App"
        ZELLE = "zelle", "Zelle"
        VENMO = "venmo", "Venmo"
        BANK = "bank", "Bank Transfer"
        CASH = "cash", "Cash"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        INITIATED = "initiated", "Initiated"
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"
        CANCELED = "canceled", "Canceled"

    class Currency(models.TextChoices):
        USD = "USD", "USD"
        KES = "KES", "KES"
        RWF = "RWF", "RWF"
        UGX = "UGX", "UGX"
        EUR = "EUR", "EUR"
        GBP = "GBP", "GBP"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payment_history",
        null=True,
        blank=True,
        help_text="User who made/owns the payment record.",
    )

    purpose = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Short label, e.g. Contribution, Membership, Invoice, Donation, Order.",
    )

    reference_code = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Internal reference, e.g. INV-00021, CONTRIB-2026-003, ORDER-1133.",
    )

    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(
        max_length=3,
        choices=Currency.choices,
        default=Currency.USD
    )

    provider = models.CharField(
        max_length=20,
        choices=Provider.choices,
        default=Provider.OTHER
    )

    payment_method = models.CharField(
        max_length=60,
        blank=True,
        default="",
        help_text="Card, Mobile Money, Bank, Wallet, etc.",
    )

    provider_payment_id = models.CharField(
        max_length=120,
        blank=True,
        default="",
        db_index=True,
        help_text="External transaction/payment ID from provider.",
    )

    provider_customer_id = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Optional external customer ID from provider.",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INITIATED
    )

    initiated_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    transaction_fee = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0
    )

    net_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Amount after fees.",
    )

    receipt_url = models.URLField(blank=True, default="")
    notes = models.TextField(blank=True, default="")
    provider_payload = models.JSONField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["provider", "provider_payment_id"]),
            models.Index(fields=["currency", "created_at"]),
        ]

    def __str__(self):
        return (
            f"{self.reference_code or 'PAY'} | "
            f"{self.amount} {self.currency} | "
            f"{self.provider} | {self.status}"
        )

    def mark_succeeded(self, completed_time=None):
        self.status = self.Status.SUCCEEDED
        self.completed_at = completed_time or timezone.now()

        if self.net_amount is None:
            self.net_amount = self.amount - (self.transaction_fee or 0)

        self.save(
            update_fields=[
                "status",
                "completed_at",
                "net_amount",
                "updated_at",
            ]
        )

    def mark_failed(self, note=""):
        self.status = self.Status.FAILED

        if note:
            self.notes = (self.notes + "\n" + note).strip() if self.notes else note

        self.save(update_fields=["status", "notes", "updated_at"])


        non_negative_amount = MinValueValidator(Decimal("0.00"))

class PaymentPlan(models.Model):
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name

class PaymentSubplan(models.Model):
    plan = models.ForeignKey(
        PaymentPlan,
        on_delete=models.PROTECT,
        related_name="subplans"
    )
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name

class PaymentInformation(models.Model):

    PAYMENT_METHOD_CHOICES = [
        ("cash", "Cash"),
        ("mpesa", "M-Pesa"),
        ("zelle", "Zelle"),
        ("cash_app", "Cash App"),
        ("bank_transfer", "Bank Transfer"),
        ("card", "Card"),
        ("other", "Other"),
    ]

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payment_information_records"
    )

    plan = models.ForeignKey(
        PaymentPlan,
        on_delete=models.PROTECT
    )

    subplan = models.ForeignKey(
        PaymentSubplan,
        on_delete=models.PROTECT,
        null=True,
        blank=True
    )

    service_fee = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[non_negative_amount]
    )

    down_payment = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[non_negative_amount]
    )

    student_discount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[non_negative_amount]
    )

    remaining_balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[non_negative_amount]
    )

    payment_method = models.CharField(
        max_length=50,
        choices=PAYMENT_METHOD_CHOICES
    )

    contract_submission_date = models.DateField(
        null=True,
        blank=True
    )

    client_signature_reference = models.CharField(
        max_length=255,
        blank=True
    )

    client_signed_on = models.DateField(
        null=True,
        blank=True
    )

    company_representative = models.CharField(
        max_length=150,
        blank=True
    )

    representative_signed_on = models.DateField(
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "Payment Information"
        verbose_name_plural = "Payment Information"

    def clean(self):
        super().clean()

        if self.plan_id and self.subplan_id:
            if not PaymentSubplan.objects.filter(
                pk=self.subplan_id,
                plan_id=self.plan_id
            ).exists():
                raise ValidationError({
                    "subplan": (
                        "The selected subplan must belong "
                        "to the selected payment plan."
                    )
                })

    def __str__(self):
        return f"{self.customer} - {self.plan}"