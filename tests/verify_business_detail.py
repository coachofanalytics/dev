import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from marketplace.models import BusinessProfile, SavedItem


@pytest.mark.django_db
def test_business_detail_page_loads():
    # Create a test user and their business profile
    user = User.objects.create_user(username="testbusiness", password="password123")
    BusinessProfile.objects.create(user=user, company_name="Test Company", industry="Other")

    client = Client()
    # No login required for business_detail view based on views.py (it doesn't have @login_required)
    url = reverse("marketplace:business_detail", kwargs={"business_id": user.id})
    response = client.get(url)

    assert response.status_code == 200
    assert "Test Company" in response.content.decode()
    # Verify fixed links are present
    assert f"profile/{user.username}/" in response.content.decode()
    assert f"mailto:{user.email}" in response.content.decode()


@pytest.mark.django_db
def test_save_item_functionality():
    user = User.objects.create_user(username="testuser", password="password123")
    business_user = User.objects.create_user(username="bizuser", password="password123")
    business = BusinessProfile.objects.create(
        user=business_user, company_name="Biz Corp", industry="Other"
    )

    client = Client()
    client.force_login(user)

    url = reverse("marketplace:save_item")
    data = {"content_type": "businessprofile", "object_id": business.id}

    # Test saving
    response = client.post(url, data)
    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["saved"] is True
    assert SavedItem.objects.filter(user=user, object_id=business.id).exists()

    # Test unsaving
    response = client.post(url, data)
    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["saved"] is False
    assert not SavedItem.objects.filter(user=user, object_id=business.id).exists()
