from decimal import Decimal

from marketplace.models import EquityPosition, Investment, ValuationSnapshot


class ROIService:
    """
    Service to calculate Return on Investment (ROI) and project future value.
    Handles both Equity-based and Revenue-Share models.
    """

    @staticmethod
    def calculate_current_value(investment):
        """
        Calculate the current value of an investment based on the business's
        latest valuation.

        Formula: (Ownership % * Current Company Valuation)
        """
        if not investment.equity_percentage or investment.equity_percentage <= 0:
            return Decimal("0.00")

        business_profile = getattr(investment.business, "business_profile", None)
        if not business_profile:
            return investment.amount  # Fallback to cost basis

        # Try to get the latest business valuation
        latest_valuation = (
            ValuationSnapshot.objects.filter(business=investment.business)
            .order_by("-valuation_date")
            .first()
        )

        if latest_valuation:
            return (latest_valuation.valuation_amount * investment.equity_percentage) / 100

        # Fallback to cost basis if no valuation data exists
        return investment.amount

    @staticmethod
    def calculate_roi_percentage(investment):
        """
        Calculate simple ROI percentage.
        ((Current Value - Cost Basis) / Cost Basis) * 100
        """
        current_value = ROIService.calculate_current_value(investment)
        cost_basis = investment.amount

        if cost_basis == 0:
            return Decimal("0.00")

        roi = ((current_value - cost_basis) / cost_basis) * 100
        return roi.quantize(Decimal("0.01"))

    @staticmethod
    def project_revenue_share_returns(investment, years=3, growth_rate=0.10):
        """
        Project returns for a Revenue Share investment.
        """
        if investment.opportunity.investment_type != "revenue_share":
            return None

        business_profile = getattr(investment.business, "business_profile", None)
        business_profile.annual_revenue if business_profile else Decimal("0.00")

        # Logic: If I own X% of revenue (or strict repayment terms)
        # This requires detailed rev-share terms (cap, percentage of gross, etc.)
        # Placeholder for now.
        return {}

    @staticmethod
    def project_equity_growth(investment, years=5, yearly_growth_rate=0.20):
        """
        Project future value of equity based on compounded annual growth rate (CAGR).
        """
        current_value = ROIService.calculate_current_value(investment)
        projections = []

        val = current_value
        rate = Decimal(str(yearly_growth_rate))

        for year in range(1, years + 1):
            val = val * (1 + rate)
            projections.append(
                {
                    "year": year,
                    "projected_value": val.quantize(Decimal("0.01")),
                    "roi": (((val - investment.amount) / investment.amount) * 100).quantize(
                        Decimal("0.01")
                    ),
                }
            )

        return projections

    @classmethod
    def get_roi_projection(cls, investor_user, investment_id=None):
        """
        Calculate ROI projection based on valuation snapshots.

        Returns:
            {
                'current_value': Decimal,
                'invested_amount': Decimal,
                'absolute_gain': Decimal,
                'roi_percentage': Decimal,
                'investments': [
                    {'date': '2024-01', 'value': Decimal, 'roi': Decimal},
                    ...
                ]
            }
        """
        if investment_id:
            investments = Investment.objects.filter(id=investment_id, investor=investor_user)
        else:
            investments = Investment.objects.filter(
                investor=investor_user, status__in=["active", "funds_allocated"]
            )

        projection_data = []
        total_invested = Decimal("0")
        total_current_value = Decimal("0")

        for investment in investments:
            total_invested += investment.amount

            # Get equity position
            equity = EquityPosition.objects.filter(
                source_investment=investment, is_active=True
            ).first()

            if not equity:
                continue

            # Get latest valuation
            latest_valuation = ValuationSnapshot.objects.filter(
                business=investment.business
            ).first()

            if latest_valuation:
                equity_value = (latest_valuation.valuation_amount * equity.percentage) / 100
                total_current_value += equity_value

                projection_data.append(
                    {
                        "business": investment.business.username,
                        "invested": investment.amount,
                        "equity_pct": equity.percentage,
                        "current_valuation": latest_valuation.valuation_amount,
                        "current_equity_value": equity_value,
                        "roi": (
                            ((equity_value - investment.amount) / investment.amount * 100)
                            if investment.amount > 0
                            else Decimal("0")
                        ),
                    }
                )

        absolute_gain = total_current_value - total_invested
        roi_percentage = (
            (absolute_gain / total_invested * 100) if total_invested > 0 else Decimal("0")
        )

        return {
            "invested_amount": total_invested,
            "current_value": total_current_value,
            "absolute_gain": absolute_gain,
            "roi_percentage": roi_percentage,
            "investments": projection_data,
        }
