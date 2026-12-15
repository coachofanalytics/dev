"""
What visitors send through the public website forms. Every record is read in the admin panel.
"""

from django.db import models


class ContactMessage(models.Model):
    """A message from the contact form on the home page or the contact page."""

    SUBJECT_CHOICES = [
        ("investment", "Investment Inquiry"),
        ("partnership", "Partnership Opportunity"),
        ("services", "Services Inquiry"),
        ("general", "General Inquiry"),
        ("other", "Other"),
    ]

    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    subject = models.CharField(max_length=20, choices=SUBJECT_CHOICES)
    message = models.TextField(max_length=5000)
    is_handled = models.BooleanField("handled", default=False)
    created_at = models.DateTimeField("received", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name}: {self.get_subject_display()}"


class PartnerInquiry(models.Model):
    """An inquiry from the form on the partners page."""

    ORGANIZATION_TYPE_CHOICES = [
        ("government", "Government/County"),
        ("private", "Private Company"),
        ("ngo", "NGO/Development Agency"),
        ("diaspora", "Diaspora Association"),
        ("academic", "Academic Institution"),
        ("other", "Other"),
    ]

    organization = models.CharField("organization name", max_length=200)
    contact_person = models.CharField(max_length=120)
    email = models.EmailField()
    organization_type = models.CharField(max_length=20, choices=ORGANIZATION_TYPE_CHOICES)
    interest = models.TextField("partnership interest", max_length=5000)
    is_handled = models.BooleanField("handled", default=False)
    created_at = models.DateTimeField("received", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "partner inquiries"

    def __str__(self):
        return f"{self.organization} ({self.contact_person})"


class NewsletterSubscriber(models.Model):
    """An email address from the newsletter form on the news page."""

    email = models.EmailField(unique=True)
    is_active = models.BooleanField("subscribed", default=True)
    created_at = models.DateTimeField("subscribed on", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.email


class NewsComment(models.Model):
    """A comment on a news article. It is public only after someone approves it in the admin panel."""

    article_slug = models.SlugField("article", max_length=100)
    name = models.CharField(max_length=120)
    email = models.EmailField()
    comment = models.TextField(max_length=3000)
    is_approved = models.BooleanField("approved", default=False)
    created_at = models.DateTimeField("received", auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} on {self.article_slug}"
