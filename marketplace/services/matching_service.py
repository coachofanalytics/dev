from decimal import Decimal
from typing import Any, Dict, List, Optional

from django.contrib.auth import get_user_model

from accounts.models import InvestmentPreferences
from marketplace.models import InvestmentOpportunity

User = get_user_model()


class MatchingService:
    """
    Service for matching investors with business opportunities based on preferences.
    """

    # Investment size ranges (min, max) in USD
    SIZE_RANGES = {
        "micro": (Decimal("1000"), Decimal("10000")),
        "small": (Decimal("10000"), Decimal("50000")),
        "medium": (Decimal("50000"), Decimal("250000")),
        "large": (Decimal("250000"), Decimal("1000000")),
        "enterprise": (Decimal("1000000"), Decimal("999999999999")),
    }

    @classmethod
    def get_matches_for_investor(cls, user: User, limit: int = 6) -> List[Dict[str, Any]]:
        """
        Get matched opportunities for an investor.

        Args:
            user: The investor user
            limit: Max number of matches to return

        Returns:
            List of dictionaries with 'opportunity' and 'match_score'
        """
        try:
            prefs = user.investment_preferences
        except InvestmentPreferences.DoesNotExist:
            return []

        # Get all open opportunities
        opportunities = InvestmentOpportunity.objects.filter(status="open").select_related(
            "business__business_profile"
        )

        matches = []

        # Pre-process preferences
        preferred_industries = [i.strip().lower() for i in prefs.get_preferred_industries_list()]
        preferred_stages = (
            [s.lower() for s in prefs.preferred_stages] if prefs.preferred_stages else []
        )
        pref_size_range = cls.SIZE_RANGES.get(prefs.investment_size)

        # Check if investor has set any preferences at all
        has_preferences = bool(preferred_industries or preferred_stages or pref_size_range)

        for opp in opportunities:
            score, breakdown = cls._calculate_match_score(
                opp, preferred_industries, preferred_stages, pref_size_range, has_preferences
            )

            if score > 0:
                matches.append(
                    {
                        "opportunity": opp,
                        "match_score": score,
                        "match_percentage": int(score * 100),
                        "breakdown": breakdown,
                    }
                )

        # Sort by score descending
        matches.sort(key=lambda x: x["match_score"], reverse=True)

        return matches[:limit]

    @classmethod
    def has_preferences(cls, user: User) -> bool:
        """Check if the user has set investment preferences."""
        try:
            prefs = user.investment_preferences
            preferred_industries = [
                i.strip().lower() for i in prefs.get_preferred_industries_list()
            ]
            preferred_stages = (
                [s.lower() for s in prefs.preferred_stages] if prefs.preferred_stages else []
            )
            pref_size_range = cls.SIZE_RANGES.get(prefs.investment_size)
            return bool(preferred_industries or preferred_stages or pref_size_range)
        except InvestmentPreferences.DoesNotExist:
            return False

    @staticmethod
    def _calculate_match_score(
        opportunity: InvestmentOpportunity,
        preferred_industries: List[str],
        preferred_stages: List[str],
        pref_size_range: Optional[tuple],
        has_preferences: bool = True,
    ) -> tuple:
        """
        Calculate weighted match score (0.0 to 1.0).

        Weights:
        - Industry: 40%
        - Stage: 30%
        - Amount: 30%

        Returns:
            tuple: (score, breakdown_dict)
        """
        # If investor has no preferences set, return 0 score
        if not has_preferences:
            return (
                0.0,
                {"industry": False, "stage": False, "amount": False, "no_preferences": True},
            )

        score = 0.0
        breakdown = {"industry": False, "stage": False, "amount": False}

        # 1. Industry Match (40%)
        opp_industry = opportunity.industry.lower() if opportunity.industry else ""
        if preferred_industries:
            if opp_industry in preferred_industries or "all" in preferred_industries:
                score += 0.4
                breakdown["industry"] = True
        # If no industry preference set, don't award points (preference not configured)

        # 2. Stage Match (30%)
        opp_stage = opportunity.stage.lower() if opportunity.stage else ""
        if preferred_stages:
            if opp_stage in preferred_stages:
                score += 0.3
                breakdown["stage"] = True
        # If no stage preference set, don't award points

        # 3. Investment Amount Match (30%)
        if pref_size_range:
            pref_min, pref_max = pref_size_range
            if opportunity.minimum_investment and opportunity.minimum_investment <= pref_max:
                score += 0.3
                breakdown["amount"] = True
        # If no size preference set, don't award points

        return (score, breakdown)
