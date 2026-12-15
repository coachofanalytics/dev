import os
import sys
import traceback
from decimal import Decimal

import django
from django.conf import settings

if not settings.configured:
    # Add project root to path
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "biashara_bridges.settings")
    try:
        django.setup()
    except Exception as e:
        print(f"Setup warning: {e}")

from django.contrib.auth import get_user_model

from accounts.models import Category, InvestmentPreferences, UserProfile
from marketplace.models import BusinessProfile, InvestmentOpportunity
from marketplace.services.matching_service import MatchingService

User = get_user_model()


def run_test():
    print("\n>>> TESTING MATCHING LOGIC")

    try:
        # 1. Setup Data
        # Ensure categories exist
        cat_business, _ = Category.objects.get_or_create(
            name="Business", defaults={"slug": "business"}
        )
        cat_investor, _ = Category.objects.get_or_create(
            name="Investor", defaults={"slug": "investor"}
        )

        # Create Business User
        biz_user, created = User.objects.get_or_create(
            username="biz_match_test", defaults={"email": "biz@test.com"}
        )
        if created:
            biz_user.set_password("pass123")
            biz_user.save()
            # Profile created by signal
            p = UserProfile.objects.get(user=biz_user)
            p.category = cat_business
            p.save()

            BusinessProfile.objects.get_or_create(
                user=biz_user, defaults={"company_name": "Test Tech Inc", "industry": "Technology"}
            )

        # Create Opportunity
        opp, created = InvestmentOpportunity.objects.get_or_create(
            business=biz_user,
            title="AI Startup Funding",
            defaults={
                "description": "AI for agriculture",
                "amount_seeking": Decimal("100000"),
                "minimum_investment": Decimal("10000"),
                "equity_percentage": Decimal("10.0"),
                "industry": "Technology",
                "stage": "seed",
                "status": "open",
            },
        )
        if not created:
            # Ensure attributes match test expectation
            opp.industry = "Technology"
            opp.stage = "seed"
            opp.minimum_investment = Decimal("10000")
            opp.save()

        print(
            f"Opportunity: {opp.title} (Ind: {opp.industry}, Stage: {opp.stage}, Min: {opp.minimum_investment})"
        )

        # Create Investor User
        inv_user, created = User.objects.get_or_create(
            username="inv_match_test", defaults={"email": "inv@test.com"}
        )
        if created:
            inv_user.set_password("pass123")
            inv_user.save()
            # Profile created by signal
            p = UserProfile.objects.get(user=inv_user)
            p.category = cat_investor
            p.save()

        # Set Preferences
        prefs, _ = InvestmentPreferences.objects.get_or_create(user=inv_user)
        prefs.preferred_industries = "Technology, Agriculture"
        prefs.preferred_stages = ["seed", "series_a"]
        prefs.investment_size = "small"  # 10k-50k
        prefs.save()

        print(
            f"Investor Prefs: Ind: {prefs.preferred_industries}, Stages: {prefs.preferred_stages}, Size: {prefs.investment_size}"
        )

        # 2. Run Matching
        matches = MatchingService.get_matches_for_investor(inv_user)

        print(f"\nMatches Found: {len(matches)}")
        for m in matches:
            print(
                f"- {m['opportunity'].title}: Score={m['match_score']} ({m['match_percentage']}%)"
            )

            # Assertions
            if m["opportunity"].id == opp.id:
                # Expect:
                # Ind (Tech vs Tech) = 0.4
                # Stage (Seed vs Seed) = 0.3
                # Size (10k <= 50k) = 0.3
                # Total = 1.0 (100%)
                print(f"  EXPECTED 100%? Got {m['match_percentage']}%")

        # Test Partial Match
        prefs.preferred_industries = "Health"  # Mismatch
        prefs.save()
        print("\nChanged Prefs to Health (Mismatch Industry)...")

        matches = MatchingService.get_matches_for_investor(inv_user)
        for m in matches:
            if m["opportunity"].id == opp.id:
                # Expect: Ind=0, Stage=0.3, Size=0.3 -> 0.6 (60%)
                print(f"  EXPECTED 60%? Got {m['match_percentage']}%")

    except Exception as e:
        print(f"ERROR: {e}")
        traceback.print_exc()


# Run
run_test()
