from decimal import Decimal

from ..models import Jurisdiction


class TaxService:
    """
    Service to calculate and withhold taxes based on jurisdiction.
    """

    @staticmethod
    def calculate_tax(amount: Decimal, jurisdiction_code: str) -> Decimal:
        """
        Calculate tax for a given amount and jurisdiction.
        """
        try:
            jurisdiction = Jurisdiction.objects.get(country=jurisdiction_code, is_active=True)
            tax_rate = jurisdiction.default_tax_rate

            tax_amount = amount * (tax_rate / Decimal("100"))
            return round(tax_amount, 2)

        except Jurisdiction.DoesNotExist:
            # Default fallback or error?
            # For now, return 0 if jurisdiction not configured
            return Decimal("0.00")

    @staticmethod
    def get_jurisdiction_for_user(user):
        """
        Determine tax jurisdiction for a user.
        Ideally based on UserProfile address/country.
        """
        if hasattr(user, "userprofile") and user.userprofile.country:
            return user.userprofile.country.code
        return "KE"  # Default to Kenya if unknown
