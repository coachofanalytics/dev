"""
Management command to create BusinessProfile for existing business category users.
"""

from django.core.management.base import BaseCommand

from accounts.models import UserProfile
from marketplace.models import BusinessProfile


class Command(BaseCommand):
    help = "Create BusinessProfile for existing business category users who dont have one"

    def handle(self, *args, **options):
        self.stdout.write("Creating BusinessProfiles for business users...")

        # Get all users with business category
        business_users = UserProfile.objects.filter(category__slug="business").select_related(
            "user", "category"
        )

        created_count = 0
        skipped_count = 0

        for user_profile in business_users:
            user = user_profile.user

            # Check if BusinessProfile already exists
            if BusinessProfile.objects.filter(user=user).exists():
                self.stdout.write(f"  Skipped {user.username} - BusinessProfile already exists")
                skipped_count += 1
                continue

            # Create BusinessProfile
            company_name = (
                user_profile.company_name or f"{user.get_full_name() or user.username}'s Company"
            )
            industry = user_profile.industry if user_profile.industry else "Other"

            BusinessProfile.objects.create(
                user=user,
                company_name=company_name,
                industry=industry,
            )

            self.stdout.write(
                self.style.SUCCESS(
                    f"  Created BusinessProfile for {user.username} ({company_name})"
                )
            )
            created_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"\nCompleted! Created {created_count} BusinessProfiles, skipped {skipped_count}"
            )
        )
