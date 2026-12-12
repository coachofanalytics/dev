from datetime import datetime,timedelta
from decimal import *
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from django_countries.fields import CountryField
from accounts.choices import CategoryChoices,SubCategoryChoices
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
non_negative_amount = MinValueValidator(Decimal('0.00'))


# Create your models here.
class CustomerUser(AbstractUser):
    def get_category_display_name(self):
        return dict(CategoryChoices.choices).get(self.category, 'Unknown')    

    # added this column here
    def get_subcategory_display_name(self):
        return dict(SubCategoryChoices.choices).get(self.subcategory, 'Unknown')    

    class Score(models.IntegerChoices):
        Male = 1
        Female = 2
    id = models.AutoField(primary_key=True)
    first_name = models.CharField(max_length=255)
    last_name = models.CharField(max_length=255)
    date_joined = models.DateTimeField(default=timezone.now)
    email = models.CharField(max_length=255)
    gender = models.IntegerField(choices=Score.choices, blank=True, null=True)
    phone = models.CharField(default="90001",max_length=255)
    address = models.CharField(blank=True, null=True, max_length=255)
    city = models.CharField(blank=True, null=True, max_length=255)
    state = models.CharField(blank=True, null=True, max_length=255)
    zipcode = models.CharField(blank=True, null=True, max_length=255)
    country = CountryField(blank=True, null=True)
    category = models.IntegerField(choices=CategoryChoices.choices, default=999)
    # added this column here
    sub_category = models.IntegerField(
        choices=SubCategoryChoices.choices, blank=True, null=True
    )
    is_admin = models.BooleanField("Is admin", default=False)
    is_staff = models.BooleanField("Is employee", default=False)
    is_client = models.BooleanField("Is Client", default=False)
    is_applicant = models.BooleanField("Is applicant", default=False)
    # is_employee = models.BooleanField("Is employee", default=False)
    is_employee_contract_signed = models.BooleanField(default=False)
    resume_file = models.FileField(upload_to="resumes/doc/", blank=True, null=True)

    # is_active = models.BooleanField('Is applicant', default=True)
    class Meta:
        # ordering = ["-date_joined"]
        ordering = ["username"]
        verbose_name_plural = "Users"

    @property
    def full_name(self):
        fullname = f'{self.first_name},{self.last_name}'
        return fullname
    
    @property
    def is_recent(self):
        return self.date_joined >= timezone.now() - timedelta(days=365)
    
    @property
    def days_since_joined(self):
        return (timezone.now().date() - self.date_joined.date()).days

        

NON_NEGATIVE= MinValueValidator(Decimal('0.00'))

class PaymentPlan(models.Model):
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name


class PaymentSubplan(models.Model):
    plan = models.ForeignKey(
        PaymentPlan,
        on_delete=models.PROTECT,
        related_name="subplans",
    )
    name = models.CharField(max_length=100)

    def __str__(self):
        return f"{self.plan} / {self.name}"

       

class PaymentInformation(models.Model):
   

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payment_information_records",
    )
    plan = models.ForeignKey(
        "accounts.PaymentPlan",
        on_delete=models.PROTECT,
    )
    subplan = models.ForeignKey(
        "accounts.PaymentSubplan",
        on_delete=models.PROTECT,
        blank=True,
        null=True,
    )

    service_fee = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators = [non_negative_amount],
    )
    down_payment = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[non_negative_amount],
    )
    student_discount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[non_negative_amount],
        blank=True,
        null=True,
    )
    remaining_balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[non_negative_amount],
    )

    payment_method = models.CharField(max_length=50)
    contract_submission_date = models.DateField()
    client_signature_reference = models.CharField(max_length=255)
    client_signed_on = models.DateField(blank=True, null=True)
    company_representative = models.CharField(max_length=150)
    representative_signed_on = models.DateField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")

    def clean(self):
        super().clean()

        if self.plan_id is None or self.subplan_id is None:
            return

        if not PaymentSubplan.objects.filter(
            pk=self.subplan_id,
            plan_id=self.plan_id,
        ).exists():
            raise ValidationError({
                "subplan": "Select a subplan that belongs to the selected plan."
            })

    def __str__(self):
        return f"Payment record {self.pk} for customer {self.customer_id}"