from datetime import timedelta

from django import forms
from django.contrib.auth.models import User
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone

from .models import (
    BusinessProfile,
    Investment,
    InvestmentOpportunity,
    JobApplication,
    JobOpportunity,
    MatchHistory,
)

OFFICE_FILES = (".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx")


def check_upload(upload, extensions, max_mb):
    """Refuse a new upload with the wrong type or size. A file that is already stored is kept."""
    if isinstance(upload, UploadedFile):
        if not upload.name.lower().endswith(extensions):
            raise forms.ValidationError(
                f"Please upload one of these types: {', '.join(extensions)}"
            )
        if upload.size > max_mb * 1024 * 1024:
            raise forms.ValidationError(f"The file must be {max_mb} MB or smaller.")
    return upload


def check_deadline(form):
    """A new deadline must be in the future. An old one may stay while other details are edited."""
    deadline = form.cleaned_data.get("deadline")
    is_new = form.instance.pk is None or "deadline" in form.changed_data
    if deadline and is_new and deadline < timezone.localdate():
        raise forms.ValidationError("The deadline has already passed.")
    return deadline


class BusinessProfileForm(forms.ModelForm):
    class Meta:
        model = BusinessProfile
        fields = [
            "company_name",
            "industry",
            "company_size",
            "founded_date",
            "funding_stage",
            "investment_seeking",
            "equity_offered",
            "annual_revenue",
            "business_plan",
            "pitch_deck",
            "financial_statements",
        ]
        widgets = {
            "company_name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Company Name"}
            ),
            "industry": forms.Select(attrs={"class": "form-select"}),
            "company_size": forms.Select(attrs={"class": "form-select"}),
            "founded_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "funding_stage": forms.Select(attrs={"class": "form-select"}),
            "investment_seeking": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Amount in USD"}
            ),
            "equity_offered": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Percentage (e.g., 15)"}
            ),
            "annual_revenue": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Annual Revenue in USD"}
            ),
            "business_plan": forms.FileInput(attrs={"class": "form-control"}),
            "pitch_deck": forms.FileInput(attrs={"class": "form-control"}),
            "financial_statements": forms.FileInput(attrs={"class": "form-control"}),
        }

    def clean_business_plan(self):
        return check_upload(self.cleaned_data.get("business_plan"), OFFICE_FILES, 10)

    def clean_pitch_deck(self):
        return check_upload(self.cleaned_data.get("pitch_deck"), OFFICE_FILES, 10)

    def clean_financial_statements(self):
        return check_upload(self.cleaned_data.get("financial_statements"), OFFICE_FILES, 10)


class InvestmentOpportunityForm(forms.ModelForm):
    class Meta:
        model = InvestmentOpportunity
        fields = [
            "title",
            "description",
            "industry",
            "investment_type",
            "amount_seeking",
            "minimum_investment",
            "equity_percentage",
            "stage",
            "deadline",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "e.g., Series A Funding for AI Platform",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 5,
                    "placeholder": "Describe the investment opportunity...",
                }
            ),
            "industry": forms.Select(attrs={"class": "form-select"}),
            "investment_type": forms.Select(attrs={"class": "form-select"}),
            "amount_seeking": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Amount in USD"}
            ),
            "minimum_investment": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Minimum investment amount"}
            ),
            "equity_percentage": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Equity percentage offered"}
            ),
            "stage": forms.Select(attrs={"class": "form-select"}),
            "deadline": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["deadline"].initial = timezone.localdate() + timedelta(days=90)

    def clean_deadline(self):
        return check_deadline(self)

    def clean(self):
        data = super().clean()
        seeking, minimum = data.get("amount_seeking"), data.get("minimum_investment")
        if seeking is not None and seeking <= 0:
            self.add_error("amount_seeking", "Enter an amount above zero.")
        if minimum is not None and minimum <= 0:
            self.add_error("minimum_investment", "Enter an amount above zero.")
        elif seeking and minimum and minimum > seeking:
            self.add_error(
                "minimum_investment", "The minimum cannot be more than the total you are seeking."
            )
        return data


class JobOpportunityForm(forms.ModelForm):
    class Meta:
        model = JobOpportunity
        fields = [
            "title",
            "description",
            "requirements",
            "responsibilities",
            "job_type",
            "experience_level",
            "location",
            "remote_option",
            "salary_min",
            "salary_max",
            "salary_currency",
            "deadline",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Senior Software Engineer"}
            ),
            "description": forms.Textarea(
                attrs={"class": "form-control", "rows": 4, "placeholder": "Job description..."}
            ),
            "requirements": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": "Required skills and qualifications...",
                }
            ),
            "responsibilities": forms.Textarea(
                attrs={"class": "form-control", "rows": 3, "placeholder": "Key responsibilities..."}
            ),
            "job_type": forms.Select(attrs={"class": "form-select"}),
            "experience_level": forms.Select(attrs={"class": "form-select"}),
            "location": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Nairobi, Kenya"}
            ),
            "remote_option": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "salary_min": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Minimum salary"}
            ),
            "salary_max": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "Maximum salary"}
            ),
            "salary_currency": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., USD, KES"}
            ),
            "deadline": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields["deadline"].initial = timezone.localdate() + timedelta(days=60)

    def clean_deadline(self):
        return check_deadline(self)

    def clean(self):
        data = super().clean()
        low, high = data.get("salary_min"), data.get("salary_max")
        if low is not None and low < 0:
            self.add_error("salary_min", "The salary cannot be negative.")
        if low is not None and high is not None and high < low:
            self.add_error("salary_max", "The maximum salary cannot be below the minimum.")
        return data


class JobApplicationForm(forms.ModelForm):
    class Meta:
        model = JobApplication
        fields = ["cover_letter", "resume", "portfolio_url"]
        labels = {"resume": "CV", "portfolio_url": "Link to your work (optional)"}
        help_texts = {"resume": "PDF or Word, up to 5 MB. Only the employer can open it."}
        widgets = {
            "cover_letter": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 6,
                    "maxlength": 5000,
                    "placeholder": "Why are you a good match for this job?",
                }
            ),
            "resume": forms.FileInput(attrs={"class": "form-control", "accept": ".pdf,.doc,.docx"}),
            "portfolio_url": forms.URLInput(
                attrs={"class": "form-control", "placeholder": "https://"}
            ),
        }

    def clean_resume(self):
        return check_upload(self.cleaned_data.get("resume"), (".pdf", ".doc", ".docx"), 5)


class InvestmentForm(forms.ModelForm):
    """Form for investors to initiate an investment"""

    class Meta:
        model = Investment
        fields = ["amount", "notes"]
        widgets = {
            "amount": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Investment Amount (USD)",
                    "min": "0",
                }
            ),
            "notes": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": "Optional notes or terms discussion...",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        self.opportunity = kwargs.pop("opportunity", None)
        super().__init__(*args, **kwargs)

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("Enter an amount above zero.")
        if self.opportunity:
            remaining = self.opportunity.amount_remaining
            if amount > remaining:
                raise forms.ValidationError(f"Only ${remaining:,.2f} of this round is still open.")
            # The last part of a round may be smaller than the minimum
            if amount < min(self.opportunity.minimum_investment, remaining):
                raise forms.ValidationError(
                    "Minimum investment for this opportunity is "
                    f"${self.opportunity.minimum_investment:,.2f}"
                )
        return amount


class ManualMatchForm(forms.ModelForm):
    """
    Form for staff to manually create investor-opportunity matches.
    """

    investor = forms.ModelChoiceField(
        queryset=User.objects.filter(profile__category__slug="investor").order_by("username"),
        required=True,
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    opportunity = forms.ModelChoiceField(
        queryset=InvestmentOpportunity.objects.filter(status="open").order_by("-created_at"),
        required=True,
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    match_score = forms.DecimalField(
        max_digits=5,
        decimal_places=2,
        initial=0.00,
        help_text="Enter match score 0 to 100 (manual matches default to 0)",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "1", "min": "0", "max": "100"}
        ),
    )

    admin_notes = forms.CharField(
        required=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Explain why this manual match was created...",
            }
        ),
        help_text="Required: Explain rationale for manual match",
    )

    class Meta:
        model = MatchHistory
        fields = ["investor", "opportunity", "match_score", "admin_notes"]

    def clean(self):
        cleaned_data = super().clean()
        investor = cleaned_data.get("investor")
        opportunity = cleaned_data.get("opportunity")

        # Check for duplicate match
        if investor and opportunity:
            if MatchHistory.objects.filter(investor=investor, opportunity=opportunity).exists():
                raise forms.ValidationError(
                    f"Match already exists between {investor.username} and {opportunity.title}"
                )

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.is_manual_match = True

        if commit:
            instance.save()

        return instance
