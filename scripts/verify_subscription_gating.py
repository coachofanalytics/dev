from datetime import timedelta

from django.contrib.auth.models import User
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory
from django.utils import timezone

from payments.decorators import requires_subscription_feature
from payments.models import PlanFeature, SubscriptionPlan, UserSubscription

# Setup Django environment
# os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
# django.setup()


# Mock View
@requires_subscription_feature("test_feature")
def protected_view(request):
    return "Access Granted"


def setup_test_data():
    print("Setting up test data...")
    # Create Feature
    feature, _ = PlanFeature.objects.get_or_create(
        code="test_feature", defaults={"name": "Test Feature"}
    )

    # Create Plans
    basic_plan, _ = SubscriptionPlan.objects.get_or_create(
        name="Basic Plan", slug="basic-plan-test", defaults={"price": 10.00, "duration_days": 30}
    )
    # Basic plan has NO features

    premium_plan, _ = SubscriptionPlan.objects.get_or_create(
        name="Premium Plan",
        slug="premium-plan-test",
        defaults={"price": 20.00, "duration_days": 30},
    )
    # Premium plan HAS feature
    premium_plan.plan_features.add(feature)

    # Create User
    user_name = "gating_test_user"
    try:
        user = User.objects.get(username=user_name)
        user.delete()  # Reset
    except User.DoesNotExist:
        pass

    user = User.objects.create_user(username=user_name, password="password")
    return user, basic_plan, premium_plan


def add_middleware(request):
    """Simulate middleware stack manually for request object"""
    SessionMiddleware(lambda x: None).process_request(request)
    MessageMiddleware(lambda x: None).process_request(request)
    request.session.save()


def verify():
    print(">>> VERIFYING SUBSCRIPTION GATING")

    user, basic_plan, premium_plan = setup_test_data()
    factory = RequestFactory()

    # 1. Test No Subscription
    print("\n1. Testing No Subscription...")
    request = factory.get("/protected/")
    request.user = user
    add_middleware(request)

    response = protected_view(request)

    if response.status_code == 302 and "subscriptions" in response.url:
        print("PASS: Redirected to subscriptions page (No Subscription)")
    else:
        print(f"FAIL: Expected redirect, got {response}")
        return

    # 2. Test Subscription WITHOUT Feature
    print("\n2. Testing Subscription WITHOUT Feature...")
    sub = UserSubscription.objects.create(
        user=user,
        plan=basic_plan,
        status="active",
        start_date=timezone.now(),
        end_date=timezone.now() + timedelta(days=30),
    )

    request = factory.get("/protected/")
    request.user = user
    add_middleware(request)

    response = protected_view(request)

    if response.status_code == 302 and "subscriptions" in response.url:
        print("PASS: Redirected to subscriptions page (Missing Feature)")
    else:
        print(f"FAIL: Expected redirect, got {response}")
        # print messages if possible?
        return

    # 3. Test Subscription WITH Feature
    print("\n3. Testing Subscription WITH Feature...")
    # Upgrade subscription
    sub.plan = premium_plan
    sub.save()

    request = factory.get("/protected/")
    request.user = user
    add_middleware(request)

    response = protected_view(request)

    if response == "Access Granted":
        print("PASS: Access Granted")
    else:
        print(f"FAIL: Expected 'Access Granted', got {response}")
        return

    print("\n>>> ALL TESTS PASSED")


if __name__ == "__main__":
    verify()
