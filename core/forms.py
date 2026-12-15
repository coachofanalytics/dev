"""
Forms on the public website pages.
"""

from django import forms

from .models import ContactMessage, NewsComment, NewsletterSubscriber, PartnerInquiry


class PublicFormMixin:
    """Bootstrap styling, plus a hidden field that only bots fill in."""

    def __init__(self, *args, size="", **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["website"] = forms.CharField(required=False, widget=forms.HiddenInput())
        for name, field in self.fields.items():
            if name == "website":
                continue
            select = isinstance(field.widget, forms.Select)
            css = "form-select" if select else "form-control"
            # Text areas keep the normal text size, as in the original page design.
            large = size == "lg" and not isinstance(field.widget, forms.Textarea)
            classes = f"{css} {css}-lg" if large else css
            if self.is_bound and name in self.errors:
                classes += " is-invalid"
            field.widget.attrs["class"] = classes

    @property
    def is_spam(self):
        return bool(self.cleaned_data.get("website"))


class ContactMessageForm(PublicFormMixin, forms.ModelForm):
    class Meta:
        model = ContactMessage
        fields = ["name", "email", "phone", "subject", "message"]
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel"}),
            "message": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["subject"].choices = [
            ("", "Select subject..."),
            *ContactMessage.SUBJECT_CHOICES,
        ]


class PartnerInquiryForm(PublicFormMixin, forms.ModelForm):
    class Meta:
        model = PartnerInquiry
        fields = ["organization", "contact_person", "email", "organization_type", "interest"]
        widgets = {
            "organization": forms.TextInput(attrs={"placeholder": "Your organization"}),
            "contact_person": forms.TextInput(attrs={"placeholder": "Full name"}),
            "email": forms.EmailInput(attrs={"placeholder": "email@example.com"}),
            "interest": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "Briefly describe your partnership interest...",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["organization_type"].choices = [
            ("", "Select type..."),
            *PartnerInquiry.ORGANIZATION_TYPE_CHOICES,
        ]


class NewsletterForm(PublicFormMixin, forms.Form):
    """Not a ModelForm: signing up twice is fine and must not reveal who is already subscribed."""

    email = forms.EmailField(
        max_length=254,
        widget=forms.EmailInput(attrs={"placeholder": "Your email", "aria-label": "Your email"}),
    )

    def save(self):
        subscriber, created = NewsletterSubscriber.objects.get_or_create(
            email=self.cleaned_data["email"].lower()
        )
        if not created and not subscriber.is_active:
            subscriber.is_active = True
            subscriber.save(update_fields=["is_active"])
        return subscriber


class NewsCommentForm(PublicFormMixin, forms.ModelForm):
    class Meta:
        model = NewsComment
        fields = ["name", "email", "comment"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Your Name", "aria-label": "Your name"}),
            "email": forms.EmailInput(
                attrs={"placeholder": "Your Email", "aria-label": "Your email"}
            ),
            "comment": forms.Textarea(
                attrs={"rows": 4, "placeholder": "Your Comment", "aria-label": "Your comment"}
            ),
        }
