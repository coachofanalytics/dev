import os
import sys

import django

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402

User = get_user_model()


def reset_passwords():
    usernames = [
        "business_user_1",
        "business_user_2",
        "business_user_3",
        "investor_user_1",
        "investor_user_2",
        "investor_user_3",
    ]

    print("Resetting passwords for test users...")

    # Get categories (assuming they exist, otherwise script might fail but typically they should from seeding)
    from accounts.models import Category, UserProfile

    try:
        biz_cat = Category.objects.get(slug="business")
        inv_cat = Category.objects.get(slug="investor")
    except Category.DoesNotExist:
        print("Categories business/investor missing. Run migration or seed categories first.")
        return

    for username in usernames:
        category = biz_cat if "business" in username else inv_cat

        user, created = User.objects.get_or_create(
            username=username, defaults={"email": f"{username}@example.com"}
        )

        # Always set password
        user.set_password("password123")
        user.save()

        # Ensure profile exists
        UserProfile.objects.get_or_create(user=user, defaults={"category": category})

        action = "Created" if created else "Updated"
        print(f"✅ {action} user {username} with password 'password123'")


if __name__ == "__main__":
    reset_passwords()
