"""The public website forms must save what visitors send, show it in admin, and only then say thank you."""

import re
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from core.models import ContactMessage, NewsComment, NewsletterSubscriber, PartnerInquiry
from core.tasks import send_public_form_notification

pytestmark = pytest.mark.django_db

ARTICLE = reverse("core:news_detail", args=["sdda-meeting"])
CONTACT = {
    "name": "Jane Visitor",
    "email": "jane@example.com",
    "phone": "+254 700 000000",
    "subject": "investment",
    "message": "I would like to invest in Machakos.",
}
PARTNER = {
    "organization": "Example NGO",
    "contact_person": "Jane Visitor",
    "email": "jane@example.com",
    "organization_type": "ngo",
    "interest": "Water projects",
}
COMMENT = {"name": "Jane", "email": "jane@example.com", "comment": "Great <b>news</b>"}

FORMS = [
    pytest.param(reverse("core:landing"), CONTACT, ContactMessage, id="home"),
    pytest.param(reverse("core:contact"), CONTACT, ContactMessage, id="contact"),
    pytest.param(reverse("core:partners"), PARTNER, PartnerInquiry, id="partners"),
    pytest.param(
        reverse("core:news"), {"email": "jane@example.com"}, NewsletterSubscriber, id="newsletter"
    ),
    pytest.param(ARTICLE, COMMENT, NewsComment, id="comment"),
]


@pytest.fixture(autouse=True)
def isolated():
    """Fresh rate limits, and no real message queue."""
    cache.clear()
    with patch("core.public_forms.send_public_form_notification.apply_async") as queue:
        yield queue


@pytest.mark.parametrize("url,data,model", FORMS)
def test_form_saves_then_thanks_once_and_shows_in_admin(url, data, model, admin_client):
    # Like a browser: load the page, take the token from its form, send it.
    client = Client(enforce_csrf_checks=True)
    html = client.get(url).content.decode()
    assert "Thank you!" not in html
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
    for name in data:
        assert f'name="{name}"' in html

    response = client.post(url, {**data, "csrfmiddlewaretoken": token})
    assert response.status_code == 302
    record = model.objects.get()
    for name, value in data.items():
        assert getattr(record, name) == value

    target, anchor = response["Location"].split("#")
    html = client.get(target).content.decode()
    assert "Thank you!" in html
    assert f'id="{anchor}"' in html
    assert "Thank you!" not in client.get(target).content.decode()

    admin_page = admin_client.get(reverse(f"admin:core_{model._meta.model_name}_changelist"))
    assert "jane@example.com" in admin_page.content.decode() or model is NewsComment
    assert admin_page.context["cl"].result_count == 1


@pytest.mark.parametrize("url,data,model", FORMS)
def test_invalid_form_saves_nothing_and_shows_the_error(url, data, model, client):
    response = client.post(url, {**data, "email": "not an email"})
    assert response.status_code == 200
    html = response.content.decode()
    assert "Enter a valid email address." in html
    assert "Thank you!" not in html
    assert not model.objects.exists()


@pytest.mark.parametrize("url,data,model", FORMS)
def test_bot_filling_the_hidden_field_is_not_saved(url, data, model, client):
    assert client.post(url, {**data, "website": "http://spam.example"}).status_code == 302
    assert not model.objects.exists()


def test_too_many_messages_are_refused(client):
    url = reverse("core:contact")
    for _ in range(10):
        assert client.post(url, CONTACT).status_code == 302
    response = client.post(url, CONTACT)
    assert "Please try again in an hour" in response.content.decode()
    assert ContactMessage.objects.count() == 10


def test_subscribing_twice_keeps_one_record(client):
    url = reverse("core:news")
    client.post(url, {"email": "Jane@example.com"})
    NewsletterSubscriber.objects.update(is_active=False)
    assert client.post(url, {"email": "jane@example.com"}).status_code == 302
    assert NewsletterSubscriber.objects.get().is_active


def test_comment_is_public_only_after_approval_and_is_escaped(client, admin_client):
    client.post(ARTICLE, COMMENT)
    client.get(ARTICLE)
    assert "Great" not in client.get(ARTICLE).content.decode()

    comment = NewsComment.objects.get()
    admin_client.post(
        reverse("admin:core_newscomment_changelist"),
        {"action": "approve", "_selected_action": [comment.pk]},
    )
    html = client.get(ARTICLE).content.decode()
    assert "Great &lt;b&gt;news&lt;/b&gt;" in html
    assert "jane@example.com" not in html


def test_team_is_emailed_after_the_save(client, isolated, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        client.post(reverse("core:contact"), CONTACT)
    send_public_form_notification(*isolated.call_args.kwargs["args"])
    message = mail.outbox[-1]
    assert message.to == ["info@biasharabridges.com"]
    assert message.reply_to == ["jane@example.com"]
    assert CONTACT["message"] in message.body


def test_visitor_still_succeeds_when_the_queue_is_down(
    client, isolated, django_capture_on_commit_callbacks
):
    isolated.side_effect = ConnectionError
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(reverse("core:contact"), CONTACT).status_code == 302
    assert ContactMessage.objects.exists()


def test_website_queues_tasks_in_the_configured_broker(settings):
    assert send_public_form_notification.app.conf.broker_url == settings.CELERY_BROKER_URL
