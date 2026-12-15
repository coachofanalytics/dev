from decimal import Decimal

import requests
from django.conf import settings
from django.utils import timezone

from compliance.models import SanctionCheckResult


class OFACService:
    """
    Integration with OpenSanctions API for OFAC screening.
    """

    @staticmethod
    def check_user(user):
        """
        Check user against OFAC sanctions list.

        Returns:
            SanctionCheckResult instance
        """
        if not settings.OFAC_CHECK_ENABLED:
            return SanctionCheckResult.objects.create(
                user=user, status="clear", api_response={"message": "OFAC checks disabled"}
            )

        if not settings.OPENSANCTIONS_API_KEY:
            return SanctionCheckResult.objects.create(
                user=user, status="error", api_response={"error": "API key not configured"}
            )

        # Prepare search query
        search_name = user.get_full_name() or user.username

        headers = {
            "Authorization": f"Bearer {settings.OPENSANCTIONS_API_KEY}",
            "Content-Type": "application/json",
        }

        payload = {"schema": "Person", "properties": {"name": [search_name]}}

        # Add country if available
        if hasattr(user, "profile") and user.profile.country:
            payload["properties"]["country"] = [user.profile.country]

        try:
            response = requests.post(
                settings.OPENSANCTIONS_API_URL, json=payload, headers=headers, timeout=10
            )
            response.raise_for_status()
            data = response.json()

            # Parse response
            results = data.get("results", [])

            if not results:
                # No match - clear
                return SanctionCheckResult.objects.create(
                    user=user, status="clear", api_response=data
                )

            # Check match scores
            best_match = max(results, key=lambda x: x.get("score", 0))
            match_score = Decimal(str(best_match.get("score", 0) * 100))

            if match_score >= 80:
                status = "confirmed_match"
            elif match_score >= 50:
                status = "potential_match"
            else:
                status = "clear"

            return SanctionCheckResult.objects.create(
                user=user,
                status=status,
                api_response=data,
                match_score=match_score,
                sanctioned_entity_name=best_match.get("caption", ""),
            )

        except requests.exceptions.RequestException as e:
            return SanctionCheckResult.objects.create(
                user=user, status="error", api_response={"error": str(e)}
            )

    @staticmethod
    def get_latest_check(user):
        """Get most recent sanction check for user."""
        return SanctionCheckResult.objects.filter(user=user).first()

    @staticmethod
    def needs_recheck(user, days=90):
        """
        Determine if user needs re-screening.
        Re-check every 90 days or if never checked.
        """
        latest = OFACService.get_latest_check(user)

        if not latest:
            return True

        if latest.status == "error":
            return True

        cutoff_date = timezone.now() - timezone.timedelta(days=days)
        return latest.check_date < cutoff_date
