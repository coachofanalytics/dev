from django import forms
from django.contrib.auth.forms import AuthenticationForm

from core.choices import INDUSTRY_CHOICES

from .models import Category, InvestmentPreferences, UserProfile
from .shared_email import account_type, account_type_name, email_is_taken


class EmailAwareLoginForm(AuthenticationForm):
    def get_invalid_login_error(self):
        accounts = getattr(self.request, "accounts_to_choose_from", None)
        if not accounts:
            return super().get_invalid_login_error()
        names = ", ".join(f"{user.username} ({account_type_name(user)})" for user in accounts)
        return forms.ValidationError(
            "You have more than one account with this email address and password. "
            f"Please log in with the username instead: {names}"
        )


class ProfileEditForm(forms.ModelForm):
    """
    Form for users to edit their profile information.
    """

    first_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Enter first name"}),
    )
    last_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Enter last name"}),
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(
            attrs={"class": "form-control", "placeholder": "your.email@example.com"}
        ),
    )

    class Meta:
        model = UserProfile
        fields = [
            "profile_image",
            "bio",
            "company_name",
            "job_title",
            "phone",
            "date_of_birth",
            "alternate_email",
            "location",
            "address",
            "website",
            "linkedin_url",
            "twitter_handle",
            "facebook_url",
            "years_of_experience",
            "industry",
            "skills",
            "document",
        ]
        widgets = {
            "profile_image": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "bio": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Tell us about yourself or your business",
                }
            ),
            "company_name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Company or Organization name"}
            ),
            "job_title": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., CEO, Manager, Developer"}
            ),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "+1234567890"}),
            "date_of_birth": forms.DateInput(
                format="%Y-%m-%d", attrs={"class": "form-control", "type": "date"}
            ),
            "alternate_email": forms.EmailInput(
                attrs={"class": "form-control", "placeholder": "alternative.email@example.com"}
            ),
            "location": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "City, Country"}
            ),
            "address": forms.Textarea(
                attrs={"class": "form-control", "rows": 2, "placeholder": "Full address (optional)"}
            ),
            "website": forms.URLInput(
                attrs={"class": "form-control", "placeholder": "https://www.example.com"}
            ),
            "linkedin_url": forms.URLInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "https://www.linkedin.com/in/yourprofile",
                }
            ),
            "twitter_handle": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "yourusername (without @)"}
            ),
            "facebook_url": forms.URLInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "https://www.facebook.com/yourprofile",
                }
            ),
            "years_of_experience": forms.NumberInput(
                attrs={"class": "form-control", "placeholder": "e.g., 5", "min": "0"}
            ),
            "industry": forms.Select(attrs={"class": "form-select"}),
            "skills": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": "e.g., Python, Django, Project Management, Marketing",
                }
            ),
            "document": forms.FileInput(
                attrs={"class": "form-control", "accept": ".pdf,.doc,.docx"}
            ),
        }

    new_email = None  # set when the member asks for a different email address

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super(ProfileEditForm, self).__init__(*args, **kwargs)
        if self.user:
            self.fields["first_name"].initial = self.user.first_name
            self.fields["last_name"].initial = self.user.last_name
            self.fields["email"].initial = self.user.email

    def clean_date_of_birth(self):
        from django.utils import timezone

        born = self.cleaned_data.get("date_of_birth")
        if born:
            today = timezone.localdate()
            age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
            if not 18 <= age <= 120:
                raise forms.ValidationError("You must be at least 18 years old.")
        return born

    def clean_profile_image(self):
        """
        Validate uploaded profile image size and type.
        """
        import mimetypes

        from django.core.files.uploadedfile import UploadedFile

        image = self.cleaned_data.get("profile_image")

        if image:
            # Only validate new uploads, not existing files
            if not isinstance(image, UploadedFile):
                return image

            # Check file size (2MB limit for images)
            max_size = 10 * 1024 * 1024  # 10MB in bytes
            try:
                if image.size > max_size:
                    raise forms.ValidationError("Image size must not exceed 10MB.")
            except (OSError, FileNotFoundError):
                # File doesn't exist on disk (ephemeral filesystem)
                return image

            # Check file extension
            allowed_extensions = [".jpg", ".jpeg", ".png", ".gif"]
            file_name = image.name.lower()
            if not any(file_name.endswith(ext) for ext in allowed_extensions):
                raise forms.ValidationError("Only JPG, PNG, and GIF images are allowed.")

            # Check MIME type
            mime_type, _ = mimetypes.guess_type(image.name)
            allowed_mimes = ["image/jpeg", "image/png", "image/gif"]
            if mime_type not in allowed_mimes:
                raise forms.ValidationError("Invalid image type. Please upload a valid image.")

        return image

    def clean_document(self):
        """
        Validate uploaded document file size and type.
        """
        import mimetypes

        from django.core.files.uploadedfile import UploadedFile

        document = self.cleaned_data.get("document")

        if document:
            # Only validate new uploads, not existing files
            if not isinstance(document, UploadedFile):
                return document

            # Check file size (5MB limit)
            max_size = 5 * 1024 * 1024  # 5MB in bytes
            try:
                if document.size > max_size:
                    raise forms.ValidationError("File size must not exceed 5MB.")
            except (OSError, FileNotFoundError):
                # File doesn't exist on disk (ephemeral filesystem)
                return document

            # Check file extension
            allowed_extensions = [".pdf", ".doc", ".docx"]
            file_name = document.name.lower()
            if not any(file_name.endswith(ext) for ext in allowed_extensions):
                raise forms.ValidationError("Only PDF, DOC, and DOCX files are allowed.")

            # Check MIME type
            mime_type, _ = mimetypes.guess_type(document.name)
            allowed_mimes = [
                "application/pdf",
                "application/msword",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ]
            if mime_type not in allowed_mimes:
                raise forms.ValidationError("Invalid file type. Please upload a valid document.")

        return document

    def clean_email(self):
        """One address per account. A change is only applied after the new address is confirmed."""
        email = self.cleaned_data["email"]
        if self.user and email.lower() != (self.user.email or "").lower():
            if email_is_taken(email, account_type(self.user), self.user):
                raise forms.ValidationError(
                    "Another account of the same type already uses this email address."
                )
            self.new_email = email
        return email

    def save(self, commit=True):
        profile = super(ProfileEditForm, self).save(commit=False)
        if self.user:
            self.user.first_name = self.cleaned_data.get("first_name", "")
            self.user.last_name = self.cleaned_data.get("last_name", "")
            if commit:
                self.user.save()
        if commit:
            profile.save()
        return profile


# ============================================================================
# ALLAUTH CUSTOM SIGNUP FORM
# ============================================================================

from allauth.account.forms import SignupForm  # noqa: E402


class CustomSignupForm(SignupForm):
    """
    Custom signup form for django-allauth integration.
    Extends the default allauth signup form to work with existing registration system.
    """

    first_name = forms.CharField(
        max_length=30,
        required=True,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Enter first name"}),
        label="First Name",
    )

    last_name = forms.CharField(
        max_length=30,
        required=True,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Enter last name"}),
        label="Last Name",
    )

    category = forms.ModelChoiceField(
        queryset=Category.objects.filter(is_active=True),
        required=True,
        widget=forms.Select(attrs={"class": "form-control"}),
        label="Registration Type",
        help_text="Select your user type",
    )

    gdpr_consent = forms.BooleanField(
        required=True,
        label="I agree to the Terms of Service and Privacy Policy",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
        error_messages={
            "required": "You must agree to the Terms of Service and Privacy Policy to register."
        },
    )

    def save(self, request):
        from django.utils import timezone

        # Call the parent save method to create the user
        user = super().save(request)

        # Add first and last name
        user.first_name = self.cleaned_data.get("first_name", "")
        user.last_name = self.cleaned_data.get("last_name", "")
        user.save()

        # Create or update UserProfile
        category = self.cleaned_data.get("category")
        if hasattr(user, "userprofile"):
            profile = user.userprofile
            profile.category = category
        else:
            profile = UserProfile.objects.create(user=user, category=category)

        # Store GDPR consent
        if self.cleaned_data.get("gdpr_consent"):
            profile.gdpr_consent = True
            profile.gdpr_consent_date = timezone.now()
            # Get IP address from request
            x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
            if x_forwarded_for:
                ip = x_forwarded_for.split(",")[0]
            else:
                ip = request.META.get("REMOTE_ADDR")
            profile.gdpr_consent_ip = ip

        profile.save()

        return user


# ============================================================================
# INVESTMENT PREFERENCES FORM
# ============================================================================


class InvestmentPreferencesForm(forms.ModelForm):
    """
    Form for investors to set their investment preferences.
    """

    REGION_CHOICES = [
        ("East Africa", "East Africa"),
        ("West Africa", "West Africa"),
        ("North Africa", "North Africa"),
        ("Southern Africa", "Southern Africa"),
        ("Central Africa", "Central Africa"),
        ("North America", "North America"),
        ("South America", "South America"),
        ("Global", "Global (Any Region)"),
    ]

    preferred_industries_list = forms.MultipleChoiceField(
        choices=INDUSTRY_CHOICES,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
        required=False,
        label="Preferred Industries",
    )

    preferred_stages_list = forms.MultipleChoiceField(
        choices=InvestmentPreferences.INVESTMENT_STAGE_CHOICES,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
        required=False,
        label="Preferred Investment Stages",
    )

    preferred_regions_list = forms.MultipleChoiceField(
        choices=REGION_CHOICES,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
        required=False,
        label="Preferred Regions",
    )

    class Meta:
        model = InvestmentPreferences
        fields = [
            "investment_size",
            "risk_tolerance",
            "preferred_countries",
            "expected_roi",
            "investment_horizon",
            "involvement_level",
            "additional_notes",
            "receive_opportunity_alerts",
            "alert_frequency",
        ]
        widgets = {
            "investment_size": forms.Select(attrs={"class": "form-select"}),
            "risk_tolerance": forms.Select(attrs={"class": "form-select"}),
            "preferred_countries": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., Kenya, Nigeria, South Africa"}
            ),
            "expected_roi": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., 15-25% annually"}
            ),
            "investment_horizon": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "e.g., 3-5 years"}
            ),
            "involvement_level": forms.Select(
                choices=[
                    ("", "Select involvement level..."),
                    ("Silent Partner", "Silent Partner - Financial investment only"),
                    ("Advisory Role", "Advisory Role - Occasional guidance"),
                    ("Board Member", "Board Member - Strategic oversight"),
                    ("Active Management", "Active Management - Hands-on involvement"),
                ],
                attrs={"class": "form-select"},
            ),
            "additional_notes": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Any specific requirements or preferences...",
                }
            ),
            "receive_opportunity_alerts": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "alert_frequency": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Pre-populate multi-select fields from model data
        if self.instance and self.instance.pk:
            # Industries
            if self.instance.preferred_industries:
                self.fields["preferred_industries_list"].initial = [
                    i.strip() for i in self.instance.preferred_industries.split(",") if i.strip()
                ]
            # Stages
            if self.instance.preferred_stages:
                self.fields["preferred_stages_list"].initial = self.instance.preferred_stages
            # Regions
            if self.instance.preferred_regions:
                self.fields["preferred_regions_list"].initial = [
                    r.strip() for r in self.instance.preferred_regions.split(",") if r.strip()
                ]

    def save(self, commit=True):
        instance = super().save(commit=False)
        # Convert multi-select to comma-separated strings
        industries = self.cleaned_data.get("preferred_industries_list", [])
        instance.preferred_industries = ", ".join(industries) if industries else ""

        stages = self.cleaned_data.get("preferred_stages_list", [])
        instance.preferred_stages = stages if stages else []

        regions = self.cleaned_data.get("preferred_regions_list", [])
        instance.preferred_regions = ", ".join(regions) if regions else ""

        if commit:
            instance.save()
        return instance
