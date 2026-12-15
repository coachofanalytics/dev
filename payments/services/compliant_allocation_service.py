from decimal import Decimal

from compliance.services.tax_service import TaxService


class CompliantAllocationService:
    """
    Enhanced AllocationService that integrates Compliance and Tax logic.
    """

    # Base split remains 80/10/10, but the TAX portion is now dynamic based on jurisdiction
    BUSINESS_PERCENTAGE = Decimal("0.80")
    BB_PERCENTAGE = Decimal("0.10")
    DEFAULT_TAX_PERCENTAGE = Decimal("0.10")  # Used if no specific jurisdiction

    @classmethod
    def calculate_allocation(cls, amount, user):
        """
        Calculate allocations with dynamic tax rates based on user's jurisdiction.
        """
        amount = Decimal(str(amount))

        # 1. Determine Jurisdiction & Tax Rate
        jurisdiction_code = TaxService.get_jurisdiction_for_user(user)
        tax_amount = TaxService.calculate_tax(amount, jurisdiction_code)

        # If calculated tax is DIFFERENT from our default 10% model, we need to adjust.
        # Capability: Biashara Bridges architecture assumes 10% tax reserve.
        # If actual tax > 10%, we dip into Business portion? Or Investor pays more?
        # For MVP: We assume the 10% 'Tax Reserve' bucket is FLUID.
        # We Allocate the EXACT tax amount to the tax bucket.

        # Recalculate remaining pool?
        # Standard Model:
        # Gross = 100
        # BB Fee = 10 (Fixed 10%)
        # Tax = Calculated (e.g. 16% = 16)
        # Net for Business = Gross - BB - Tax

        bb_amount = amount * cls.BB_PERCENTAGE

        # Business gets the remainder
        business_amount = amount - bb_amount - tax_amount

        if business_amount < 0:
            raise ValueError("Tax/Fee burden exceeds investment amount.")

        return {
            "total_amount": amount,
            "jurisdiction_code": jurisdiction_code,
            "breakdown": {
                "business_operational": business_amount,
                "biashara_bridges_total": bb_amount,
                "tax_obligations": tax_amount,
            },
        }
