"""
Onboarding forms for simplified registration and profile completion.
"""

import random

from django import forms
from django.contrib.auth.models import User

from accounts.models import Category, UserProfile
from accounts.shared_email import TAKEN, email_is_taken


def generate_math_challenge(request):
    """Generate a math CAPTCHA and store the answer in the session."""
    a = random.randint(1, 9)
    b = random.randint(1, 9)
    op = random.choice(["+", "-"])
    if op == "-" and b > a:
        a, b = b, a
    answer = a + b if op == "+" else a - b
    request.session["captcha_answer"] = answer
    request.session["captcha_question"] = f"{a} {op} {b}"
    return f"{a} {op} {b}"


class SimplifiedRegistrationForm(forms.ModelForm):
    """
    Simplified registration form - only collects essential information.

    Fields: first_name, last_name, email, category, password
    """

    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "Enter your email",
                "autocomplete": "email",
            }
        ),
    )
    password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "placeholder": "Create a password",
                "autocomplete": "new-password",
            }
        ),
        min_length=8,
    )
    password_confirm = forms.CharField(
        label="Confirm Password",
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "placeholder": "Confirm your password",
                "autocomplete": "new-password",
            }
        ),
    )
    # Use None initially to avoid database query at module import time
    # The queryset is set in __init__ to defer database access
    category = forms.ModelChoiceField(
        queryset=None,
        widget=forms.Select(attrs={"class": "form-control"}),
        required=True,
        help_text="Select your primary role on the platform",
        empty_label="-- Select Category --",
    )
    # Honeypot field - should remain empty. Bots typically fill all fields.
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "tabindex": "-1",
                "style": "position:absolute;left:-9999px;opacity:0;height:0;width:0;",
            }
        ),
    )
    captcha_answer = forms.CharField(
        required=True,
        max_length=5,
        error_messages={"required": "Please answer the security question."},
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Your answer",
                "autocomplete": "off",
                "inputmode": "numeric",
            }
        ),
    )

    gdpr_consent = forms.BooleanField(
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
        error_messages={"required": "Please accept the terms and the privacy policy."},
    )

    def __init__(self, *args, **kwargs):
        from django.conf import settings

        self.request = kwargs.pop("request", None)
        super().__init__(*args, **kwargs)
        # Defer database query to form instantiation time
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        # When captcha is disabled (tests only), drop the required flag too
        if getattr(settings, "DISABLE_CAPTCHA", False):
            self.fields["captcha_answer"].required = False

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Bot detected.")
        return ""

    def clean_captcha_answer(self):
        # Bypass captcha when explicitly disabled (test environments only).
        from django.conf import settings

        if getattr(settings, "DISABLE_CAPTCHA", False):
            return self.cleaned_data.get("captcha_answer", "")

        answer = self.cleaned_data.get("captcha_answer", "").strip()
        expected = self.request.session.get("captcha_answer") if self.request else None
        if expected is None:
            raise forms.ValidationError("Security question expired. Please reload the page.")
        try:
            if int(answer) != int(expected):
                raise forms.ValidationError("Incorrect answer to the security question.")
        except ValueError:
            raise forms.ValidationError("Please enter a number.")
        return answer

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        widgets = {
            "first_name": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "First Name",
                    "autocomplete": "given-name",
                }
            ),
            "last_name": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Last Name",
                    "autocomplete": "family-name",
                }
            ),
        }

    def clean(self):
        """Validate passwords match, and one account of each type per email address."""
        cleaned_data = super().clean()
        category = cleaned_data.get("category")
        if category and email_is_taken(cleaned_data.get("email"), category.slug):
            self.add_error("email", TAKEN)
        password = cleaned_data.get("password")
        password_confirm = cleaned_data.get("password_confirm")

        if password and password_confirm and password != password_confirm:
            raise forms.ValidationError("Passwords do not match.")

        return cleaned_data


class CompleteProfileForm(forms.ModelForm):
    """
    Complete profile form - collects remaining profile information after email verification.

    Fields: phone, country, document (ID/passport)
    """

    phone = forms.CharField(
        max_length=20,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "+254 XXX XXX XXX",
                "autocomplete": "tel",
            }
        ),
        help_text="Enter your phone number with country code",
    )
    country = forms.CharField(
        max_length=100,
        required=True,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Kenya", "autocomplete": "country-name"}
        ),
    )
    document = forms.FileField(
        required=False,
        widget=forms.FileInput(attrs={"class": "form-control", "accept": ".pdf,.jpg,.jpeg,.png"}),
        help_text="Upload ID or Passport (optional)",
    )

    class Meta:
        model = UserProfile
        fields = ["phone", "country", "document"]

    def clean_phone(self):
        """Validate phone number format."""
        phone = self.cleaned_data.get("phone")
        # Basic validation - ensure it starts with + and contains digits
        if phone and not phone.startswith("+"):
            raise forms.ValidationError("Phone number must start with country code (e.g., +254)")
        return phone
