from ..models import Jurisdiction
from .ofac_service import OFACService


class ComplianceRulesEngine:
    """
    Engine to check transaction and user compliance against jurisdiction rules.
    """

    @staticmethod
    def check_investment_compliance(user, amount, jurisdiction_code):
        """
        Check if an investment is compliant.
        Returns (bool, reason).
        """
        # OFAC Sanctions Check
        if OFACService.needs_recheck(user):
            sanction_check = OFACService.check_user(user)

            if sanction_check.status in ["confirmed_match", "potential_match"]:
                severity = "CRITICAL" if sanction_check.status == "confirmed_match" else "WARNING"
                return (
                    False,
                    f"{severity}: OFAC match detected - {sanction_check.sanctioned_entity_name}. Manual review required.",
                )

        try:
            jurisdiction = Jurisdiction.objects.get(country=jurisdiction_code)

            if jurisdiction.requires_kyc:
                # Check if user is KYC verified
                # Assuming kyc.services has a verification check
                # For now using simple user attribute or profile check
                if not hasattr(user, "kyc_profile") or user.kyc_profile.status != "verified":
                    return False, f"KYC verification required for {jurisdiction.name}"

            # Future: Check investment limits, accredited status, etc.

            return True, "Compliant"

        except Jurisdiction.DoesNotExist:
            return True, "No specific restrictions (Default)"

    @staticmethod
    def check_cross_border_rules(origin_country, dest_country):
        """
        Check for sanctions or restrictions between countries.
        """
        # Simple high-risk country list (ISO codes)
        # In production this would be dynamic/database-driven
        HIGH_RISK_COUNTRIES = ["IR", "KP", "SY", "CU", "RU", "BY"]

        if origin_country in HIGH_RISK_COUNTRIES:
            return False, f"Origin country {origin_country} is restricted."

        if dest_country in HIGH_RISK_COUNTRIES:
            return False, f"Destination country {dest_country} is restricted."

        if origin_country == dest_country:
            return True, "Domestic transaction"

        return True, "Cross-border transaction approved"
