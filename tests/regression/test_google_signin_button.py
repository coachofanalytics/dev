"""The Google sign in buttons must POST, because social-auth-app-django 8
only starts the Google flow on a POST (a plain link gets HTTP 405)."""

import re

import pytest
from django.test import Client, override_settings
from django.urls import reverse

BEGIN_URL = reverse("social:begin", args=["google-oauth2"])

GOOGLE = override_settings(
    SOCIAL_AUTH_GOOGLE_OAUTH2_KEY="test-client-id.apps.googleusercontent.com",
    SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET="test-secret",
)


@pytest.mark.django_db
@pytest.mark.parametrize("page", ["login", "onboarding:register"])
def test_page_has_google_post_form_not_link(page):
    html = Client().get(reverse(page)).content.decode()
    assert f'<form method="post" action="{BEGIN_URL}"' in html
    assert f'href="{BEGIN_URL}"' not in html


@pytest.mark.django_db
def test_get_is_refused():
    assert Client().get(BEGIN_URL).status_code == 405


@GOOGLE
@pytest.mark.django_db
def test_post_with_csrf_redirects_to_google():
    client = Client(enforce_csrf_checks=True)
    html = client.get(reverse("login")).content.decode()
    form = html[html.index(f'action="{BEGIN_URL}"') :]
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form).group(1)
    response = client.post(BEGIN_URL, {"csrfmiddlewaretoken": token})
    assert response.status_code == 302
    assert response["Location"].startswith("https://accounts.google.com/")
    assert "client_id=test-client-id.apps.googleusercontent.com" in response["Location"]
