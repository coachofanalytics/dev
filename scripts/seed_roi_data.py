import os
import random
import sys
from datetime import timedelta

import django
from django.utils import timezone

# Add project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402

from accounts.models import Category, UserProfile  # noqa: E402
from marketplace.models import ValuationSnapshot  # noqa: E402

User = get_user_model()


def check_and_seed_data():
    print("Checking existing data...")
    snapshot_count = ValuationSnapshot.objects.count()
    print(f"Found {snapshot_count} ValuationSnapshot records.")

    if snapshot_count > 0:
        print("Data already exists. Skipping seeding.")
        return

    print("Seeding data...")

    # helper to get or create category
    def get_category(slug):
        try:
            return Category.objects.get(slug=slug)
        except Category.DoesNotExist:
            return None

    biz_cat = get_category("business")
    inv_cat = get_category("investor")

    # Get or create 3 business users
    businesses = []
    for i in range(1, 4):
        username = f"business_user_{i}"
        user, created = User.objects.get_or_create(
            username=username, defaults={"email": f"{username}@example.com"}
        )
        if created:
            user.set_password("password123")
            user.save()
            UserProfile.objects.create(user=user, category=biz_cat)
            print(f"Created business user: {username}")
        else:
            # Ensure profile exists
            UserProfile.objects.get_or_create(user=user, category=biz_cat)
            print(f"Found business user: {username}")
        businesses.append(user)

    # Get or create 3 investor users
    investors = []
    for i in range(1, 4):
        username = f"investor_user_{i}"
        user, created = User.objects.get_or_create(
            username=username, defaults={"email": f"{username}@example.com"}
        )
        if created:
            user.set_password("password123")
            user.save()
            UserProfile.objects.create(user=user, category=inv_cat)
            print(f"Created investor user: {username}")
        else:
            # Ensure profile exists
            UserProfile.objects.get_or_create(user=user, category=inv_cat)
            print(f"Found investor user: {username}")
        investors.append(user)

    # Create valuations for businesses
    print("\nGenerating valuations...")
    start_date = timezone.now().date() - timedelta(days=365)  # 1 year ago

    for business in businesses:
        current_val = random.randint(500000, 2000000)  # Start between 500k and 2M

        # Create monthly snapshots
        for month in range(12):
            date = start_date + timedelta(days=month * 30)

            # Add some random growth/decline
            change = random.uniform(-0.05, 0.10)  # -5% to +10% growth
            current_val = int(current_val * (1 + change))

            ValuationSnapshot.objects.create(
                business=business,
                valuation_date=date,
                valuation_amount=current_val,
                valuation_method="manual",
            )
            print(f"  Added snapshot for {business.username}: {date} - ${current_val:,.2f}")

    print("\nData seeding complete.")


if __name__ == "__main__":
    check_and_seed_data()
