"""
Forms for social authentication onboarding.
"""

from django import forms

from accounts.models import Category
from accounts.shared_email import account_type, accounts_with_email


class SocialAuthCategoryForm(forms.Form):
    """
    Form for selecting category during social authentication.

    This form is shown to users who register via social auth (Google/Facebook)
    to allow them to select their user category.
    """

    category = forms.ModelChoiceField(
        queryset=Category.objects.filter(is_active=True),
        required=True,
        empty_label=None,
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
        label="I am joining as a:",
        help_text="Select the category that best describes you",
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        # Only the types that this email address does not have yet
        used = {account_type(other) for other in accounts_with_email(user.email, exclude=user)}
        self.used_types = Category.objects.filter(slug__in=used - {None})
        self.fields["category"].queryset = Category.objects.filter(is_active=True).exclude(
            slug__in=used - {None}
        )
