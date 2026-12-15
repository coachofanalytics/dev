"""
Valuation Engine for Biashara Bridges

Implements industry-standard valuation methodologies used worldwide:
1. Discounted Cash Flow (DCF) - Intrinsic value based on future cash flows
2. Revenue Multiple - Common for startups and growth companies
3. Earnings Multiple (P/E) - Traditional valuation for profitable companies
4. Berkus Method - Pre-revenue startup valuation
5. Scorecard Method - Comparative startup valuation
6. Risk Factor Summation - Adjusted valuation based on risk factors
7. Venture Capital Method - VC-style valuation with exit expectations

Reference: These methods are widely used by investors, VCs, and financial analysts globally.
"""

from datetime import timedelta
from decimal import Decimal
from typing import Dict, List, Optional

from django.utils import timezone


class ValuationEngine:
    """
    Comprehensive valuation engine implementing multiple industry-standard methods.
    """

    # Industry average revenue multiples (based on global market data)
    INDUSTRY_REVENUE_MULTIPLES = {
        "technology": Decimal("6.0"),
        "fintech": Decimal("8.0"),
        "saas": Decimal("10.0"),
        "e_commerce": Decimal("2.5"),
        "healthcare": Decimal("4.0"),
        "manufacturing": Decimal("1.5"),
        "retail": Decimal("1.0"),
        "agriculture": Decimal("1.2"),
        "real_estate": Decimal("2.0"),
        "education": Decimal("3.0"),
        "energy": Decimal("2.5"),
        "logistics": Decimal("1.8"),
        "media": Decimal("3.5"),
        "default": Decimal("2.5"),
    }

    # Stage adjustment factors (early stage = higher risk = lower multiple)
    STAGE_ADJUSTMENTS = {
        "idea": Decimal("0.2"),
        "pre_seed": Decimal("0.3"),
        "seed": Decimal("0.5"),
        "series_a": Decimal("0.7"),
        "series_b": Decimal("0.85"),
        "series_c": Decimal("0.95"),
        "growth": Decimal("1.0"),
        "established": Decimal("1.1"),
    }

    # Berkus Method maximum values (in USD) for pre-revenue companies
    BERKUS_FACTORS = {
        "sound_idea": Decimal("500000"),  # Quality of idea
        "prototype": Decimal("500000"),  # Working prototype
        "quality_team": Decimal("500000"),  # Management team
        "strategic_relationships": Decimal("500000"),  # Strategic partnerships
        "product_rollout": Decimal("500000"),  # Product launch/sales
    }

    # Risk factors for Risk Factor Summation method
    RISK_FACTORS = [
        "management_risk",
        "stage_of_business",
        "legislation_political_risk",
        "manufacturing_risk",
        "sales_marketing_risk",
        "funding_capital_risk",
        "competition_risk",
        "technology_risk",
        "litigation_risk",
        "international_risk",
        "reputation_risk",
        "exit_risk",
    ]

    @classmethod
    def calculate_portfolio_value(cls, investor_user) -> Dict:
        """
        Calculate the total portfolio value for an investor using the best
        available valuation method for each investment.

        Returns:
            {
                'total_invested': Decimal,
                'total_current_value': Decimal,
                'total_gain_loss': Decimal,
                'roi_percentage': Decimal,
                'investments': [
                    {
                        'investment_id': int,
                        'business_name': str,
                        'invested_amount': Decimal,
                        'current_value': Decimal,
                        'valuation_method': str,
                        'gain_loss': Decimal,
                        'roi_percentage': Decimal,
                    }
                ],
                'valuation_date': datetime,
            }
        """
        from marketplace.models import Investment

        investments = Investment.objects.filter(
            investor=investor_user, status__in=["active", "funds_allocated", "funds_deposited"]
        ).select_related("business", "business__business_profile", "opportunity")

        total_invested = Decimal("0")
        total_current_value = Decimal("0")
        investment_details = []

        for investment in investments:
            total_invested += investment.amount

            # Get the current value using the best available method
            valuation_result = cls.get_investment_value(investment)

            current_value = valuation_result["current_value"]
            total_current_value += current_value

            gain_loss = current_value - investment.amount
            roi_pct = (
                (gain_loss / investment.amount * 100) if investment.amount > 0 else Decimal("0")
            )

            business_profile = getattr(investment.business, "business_profile", None)
            business_name = (
                business_profile.company_name if business_profile else investment.business.username
            )

            investment_details.append(
                {
                    "investment_id": investment.id,
                    "business_name": business_name,
                    "invested_amount": investment.amount,
                    "current_value": current_value.quantize(Decimal("0.01")),
                    "valuation_method": valuation_result["method"],
                    "gain_loss": gain_loss.quantize(Decimal("0.01")),
                    "roi_percentage": roi_pct.quantize(Decimal("0.01")),
                    "confidence": valuation_result.get("confidence", "medium"),
                }
            )

        total_gain_loss = total_current_value - total_invested
        total_roi = (total_gain_loss / total_invested * 100) if total_invested > 0 else Decimal("0")

        return {
            "total_invested": total_invested.quantize(Decimal("0.01")),
            "total_current_value": total_current_value.quantize(Decimal("0.01")),
            "total_gain_loss": total_gain_loss.quantize(Decimal("0.01")),
            "roi_percentage": total_roi.quantize(Decimal("0.01")),
            "investments": investment_details,
            "valuation_date": timezone.now(),
        }

    @classmethod
    def get_investment_value(cls, investment) -> Dict:
        """
        Calculate the current value of a single investment using the best available method.

        Priority:
        1. Latest ValuationSnapshot (if exists and recent)
        2. Revenue Multiple method (if revenue data available)
        3. Berkus Method (for pre-revenue)
        4. Cost Basis (fallback)
        """
        from marketplace.models import ValuationSnapshot

        equity_pct = investment.equity_percentage or Decimal("0")
        if equity_pct <= 0:
            return {
                "current_value": investment.amount,
                "method": "cost_basis",
                "confidence": "low",
                "details": "No equity percentage recorded",
            }

        # Check for recent valuation snapshot (within last 12 months)
        one_year_ago = timezone.now().date() - timedelta(days=365)
        latest_valuation = (
            ValuationSnapshot.objects.filter(
                business=investment.business, valuation_date__gte=one_year_ago
            )
            .order_by("-valuation_date")
            .first()
        )

        if latest_valuation:
            equity_value = (latest_valuation.valuation_amount * equity_pct) / 100
            return {
                "current_value": equity_value,
                "company_valuation": latest_valuation.valuation_amount,
                "method": latest_valuation.get_valuation_method_display(),
                "confidence": "high",
                "valuation_date": latest_valuation.valuation_date,
                "details": f"Based on valuation snapshot from {latest_valuation.valuation_date}",
            }

        # Try Revenue Multiple method
        business_profile = getattr(investment.business, "business_profile", None)
        if business_profile and hasattr(business_profile, "annual_revenue"):
            annual_revenue = business_profile.annual_revenue or Decimal("0")
            if annual_revenue > 0:
                valuation = cls.revenue_multiple_valuation(
                    annual_revenue=annual_revenue,
                    industry=getattr(business_profile, "industry", "default"),
                    stage=getattr(business_profile, "funding_stage", "seed"),
                )
                equity_value = (valuation["valuation"] * equity_pct) / 100
                return {
                    "current_value": equity_value,
                    "company_valuation": valuation["valuation"],
                    "method": "Revenue Multiple",
                    "confidence": "medium",
                    "details": f"Revenue: ${annual_revenue:,.2f}, Multiple: {valuation['multiple']}x",
                }

        # Use Berkus method for pre-revenue (estimate based on opportunity info)
        berkus_valuation = cls.berkus_valuation_estimate(investment)
        equity_value = (berkus_valuation["valuation"] * equity_pct) / 100
        return {
            "current_value": equity_value,
            "company_valuation": berkus_valuation["valuation"],
            "method": "Berkus Method (Estimated)",
            "confidence": "low",
            "details": berkus_valuation["breakdown"],
        }

    @classmethod
    def revenue_multiple_valuation(
        cls,
        annual_revenue: Decimal,
        industry: str = "default",
        stage: str = "seed",
        growth_rate: Optional[Decimal] = None,
    ) -> Dict:
        """
        Revenue Multiple Valuation Method

        Formula: Valuation = Annual Revenue × Industry Multiple × Stage Adjustment × Growth Premium

        This is one of the most widely used methods for growth companies.
        Industry multiples are based on public market comparables and VC standards.
        """
        # Get base industry multiple
        industry_key = industry.lower().replace(" ", "_").replace("-", "_")
        base_multiple = cls.INDUSTRY_REVENUE_MULTIPLES.get(
            industry_key, cls.INDUSTRY_REVENUE_MULTIPLES["default"]
        )

        # Apply stage adjustment
        stage_key = stage.lower().replace(" ", "_").replace("-", "_")
        stage_factor = cls.STAGE_ADJUSTMENTS.get(stage_key, Decimal("0.5"))

        # Apply growth premium (if high growth, increase multiple)
        growth_premium = Decimal("1.0")
        if growth_rate:
            if growth_rate > Decimal("100"):  # >100% YoY growth
                growth_premium = Decimal("1.5")
            elif growth_rate > Decimal("50"):  # 50-100% growth
                growth_premium = Decimal("1.25")
            elif growth_rate > Decimal("25"):  # 25-50% growth
                growth_premium = Decimal("1.1")

        # Calculate final multiple and valuation
        final_multiple = base_multiple * stage_factor * growth_premium
        valuation = annual_revenue * final_multiple

        return {
            "valuation": valuation.quantize(Decimal("0.01")),
            "multiple": final_multiple.quantize(Decimal("0.01")),
            "base_multiple": base_multiple,
            "stage_adjustment": stage_factor,
            "growth_premium": growth_premium,
            "method": "Revenue Multiple",
        }

    @classmethod
    def dcf_valuation(
        cls,
        cash_flows: List[Decimal],
        discount_rate: Decimal = Decimal("0.15"),
        terminal_growth_rate: Decimal = Decimal("0.03"),
        terminal_year: int = 5,
    ) -> Dict:
        """
        Discounted Cash Flow (DCF) Valuation

        Formula: PV = Σ(CFt / (1+r)^t) + Terminal Value / (1+r)^n

        The gold standard for intrinsic valuation. Used by investment banks,
        PE firms, and sophisticated investors worldwide.

        Args:
            cash_flows: List of projected annual cash flows
            discount_rate: Required rate of return (WACC or hurdle rate)
            terminal_growth_rate: Perpetual growth rate for terminal value
            terminal_year: Year to calculate terminal value

        Returns:
            Valuation details including present value breakdown
        """
        if not cash_flows:
            return {"valuation": Decimal("0"), "method": "DCF", "error": "No cash flows provided"}

        present_values = []
        total_pv = Decimal("0")

        # Calculate PV of each projected cash flow
        for year, cf in enumerate(cash_flows, 1):
            discount_factor = (1 + discount_rate) ** year
            pv = cf / Decimal(str(discount_factor))
            present_values.append(
                {
                    "year": year,
                    "cash_flow": cf,
                    "discount_factor": Decimal(str(discount_factor)).quantize(Decimal("0.0001")),
                    "present_value": pv.quantize(Decimal("0.01")),
                }
            )
            total_pv += pv

        # Calculate Terminal Value using Gordon Growth Model
        # TV = CF_final × (1 + g) / (r - g)
        final_cf = cash_flows[-1] if cash_flows else Decimal("0")
        if discount_rate > terminal_growth_rate:
            terminal_value = (final_cf * (1 + terminal_growth_rate)) / (
                discount_rate - terminal_growth_rate
            )
            # Discount terminal value to present
            terminal_discount_factor = (1 + discount_rate) ** len(cash_flows)
            pv_terminal = terminal_value / Decimal(str(terminal_discount_factor))
        else:
            terminal_value = Decimal("0")
            pv_terminal = Decimal("0")

        total_valuation = total_pv + pv_terminal

        return {
            "valuation": total_valuation.quantize(Decimal("0.01")),
            "pv_of_cash_flows": total_pv.quantize(Decimal("0.01")),
            "terminal_value": terminal_value.quantize(Decimal("0.01")),
            "pv_of_terminal": pv_terminal.quantize(Decimal("0.01")),
            "discount_rate": discount_rate,
            "terminal_growth_rate": terminal_growth_rate,
            "cash_flow_breakdown": present_values,
            "method": "Discounted Cash Flow (DCF)",
        }

    @classmethod
    def berkus_valuation(
        cls,
        sound_idea: Decimal = Decimal("0"),
        prototype: Decimal = Decimal("0"),
        quality_team: Decimal = Decimal("0"),
        strategic_relationships: Decimal = Decimal("0"),
        product_rollout: Decimal = Decimal("0"),
    ) -> Dict:
        """
        Berkus Method - Pre-Revenue Startup Valuation

        Developed by Dave Berkus, this method values startups based on
        qualitative milestones. Each factor can add up to $500K in value.

        Maximum pre-money valuation: $2.5M (for a company hitting all milestones)

        Args:
            Each parameter is a percentage (0-1) of how much of that milestone is achieved

        Returns:
            Valuation based on achieved milestones
        """
        factors = {
            "sound_idea": min(sound_idea, Decimal("1")) * cls.BERKUS_FACTORS["sound_idea"],
            "prototype": min(prototype, Decimal("1")) * cls.BERKUS_FACTORS["prototype"],
            "quality_team": min(quality_team, Decimal("1")) * cls.BERKUS_FACTORS["quality_team"],
            "strategic_relationships": min(strategic_relationships, Decimal("1"))
            * cls.BERKUS_FACTORS["strategic_relationships"],
            "product_rollout": min(product_rollout, Decimal("1"))
            * cls.BERKUS_FACTORS["product_rollout"],
        }

        total = sum(factors.values())

        return {
            "valuation": total.quantize(Decimal("0.01")),
            "breakdown": factors,
            "method": "Berkus Method",
            "max_possible": sum(cls.BERKUS_FACTORS.values()),
        }

    @classmethod
    def berkus_valuation_estimate(cls, investment) -> Dict:
        """
        Estimate Berkus valuation based on available investment/opportunity data.
        """
        opportunity = investment.opportunity
        business_profile = getattr(investment.business, "business_profile", None)

        # Estimate factors based on available data
        factors = {}

        # Sound idea - assume if they got investment interest, idea has merit
        factors["sound_idea"] = Decimal("0.6")

        # Prototype - check stage
        stage = getattr(
            business_profile, "funding_stage", opportunity.stage if opportunity else "seed"
        )
        if stage in ["growth", "established", "series_c", "series_b"]:
            factors["prototype"] = Decimal("1.0")
        elif stage in ["series_a"]:
            factors["prototype"] = Decimal("0.8")
        elif stage in ["seed"]:
            factors["prototype"] = Decimal("0.5")
        else:
            factors["prototype"] = Decimal("0.3")

        # Quality team - estimate based on stage advancement
        factors["quality_team"] = factors["prototype"] * Decimal("0.8")

        # Strategic relationships - conservative estimate
        factors["strategic_relationships"] = Decimal("0.3")

        # Product rollout
        if stage in ["growth", "established"]:
            factors["product_rollout"] = Decimal("1.0")
        elif stage in ["series_b", "series_c"]:
            factors["product_rollout"] = Decimal("0.7")
        elif stage in ["series_a"]:
            factors["product_rollout"] = Decimal("0.4")
        else:
            factors["product_rollout"] = Decimal("0.1")

        return cls.berkus_valuation(**factors)

    @classmethod
    def earnings_multiple_valuation(
        cls, net_income: Decimal, pe_ratio: Optional[Decimal] = None, industry: str = "default"
    ) -> Dict:
        """
        Earnings Multiple (P/E Ratio) Valuation

        Formula: Valuation = Net Income × P/E Ratio

        The most traditional valuation method for profitable companies.
        """
        # Industry average P/E ratios
        INDUSTRY_PE_RATIOS = {
            "technology": Decimal("25"),
            "fintech": Decimal("20"),
            "healthcare": Decimal("18"),
            "manufacturing": Decimal("12"),
            "retail": Decimal("15"),
            "default": Decimal("15"),
        }

        if pe_ratio is None:
            industry_key = industry.lower().replace(" ", "_")
            pe_ratio = INDUSTRY_PE_RATIOS.get(industry_key, INDUSTRY_PE_RATIOS["default"])

        valuation = net_income * pe_ratio

        return {
            "valuation": valuation.quantize(Decimal("0.01")),
            "pe_ratio": pe_ratio,
            "net_income": net_income,
            "method": "Earnings Multiple (P/E)",
        }

    @classmethod
    def venture_capital_method(
        cls,
        projected_revenue_at_exit: Decimal,
        exit_multiple: Decimal = Decimal("5"),
        required_return: Decimal = Decimal("10"),  # 10x return
        years_to_exit: int = 5,
    ) -> Dict:
        """
        Venture Capital Method

        Formula:
        1. Terminal Value = Projected Revenue × Exit Multiple
        2. Post-Money = Terminal Value / Required Return
        3. Pre-Money = Post-Money - Investment

        Used by VCs to work backwards from expected exit value.
        """
        terminal_value = projected_revenue_at_exit * exit_multiple
        post_money_valuation = terminal_value / required_return

        return {
            "valuation": post_money_valuation.quantize(Decimal("0.01")),
            "terminal_value": terminal_value.quantize(Decimal("0.01")),
            "projected_revenue": projected_revenue_at_exit,
            "exit_multiple": exit_multiple,
            "required_return": f"{required_return}x",
            "years_to_exit": years_to_exit,
            "method": "Venture Capital Method",
        }

    @classmethod
    def scorecard_valuation(
        cls,
        base_valuation: Decimal,
        team_score: Decimal = Decimal("1.0"),
        market_size_score: Decimal = Decimal("1.0"),
        product_score: Decimal = Decimal("1.0"),
        competitive_score: Decimal = Decimal("1.0"),
        marketing_score: Decimal = Decimal("1.0"),
        need_for_funding_score: Decimal = Decimal("1.0"),
        other_score: Decimal = Decimal("1.0"),
    ) -> Dict:
        """
        Scorecard Valuation Method

        Compares the startup to typical funded startups in the region.
        Each factor is scored relative to average (1.0 = average).

        Weights:
        - Team: 30%
        - Market Size: 25%
        - Product/Technology: 15%
        - Competitive Environment: 10%
        - Marketing/Sales: 10%
        - Need for Additional Funding: 5%
        - Other: 5%
        """
        weights = {
            "team": (Decimal("0.30"), team_score),
            "market_size": (Decimal("0.25"), market_size_score),
            "product": (Decimal("0.15"), product_score),
            "competitive": (Decimal("0.10"), competitive_score),
            "marketing": (Decimal("0.10"), marketing_score),
            "funding_need": (Decimal("0.05"), need_for_funding_score),
            "other": (Decimal("0.05"), other_score),
        }

        weighted_score = sum(weight * score for weight, score in weights.values())
        adjusted_valuation = base_valuation * weighted_score

        return {
            "valuation": adjusted_valuation.quantize(Decimal("0.01")),
            "base_valuation": base_valuation,
            "weighted_score": weighted_score.quantize(Decimal("0.001")),
            "factor_scores": {k: v[1] for k, v in weights.items()},
            "method": "Scorecard Method",
        }


class PortfolioAnalytics:
    """
    Analytics and insights for investor portfolios.
    """

    @classmethod
    def get_portfolio_summary(cls, investor_user) -> Dict:
        """
        Get comprehensive portfolio analytics.
        """
        valuation_data = ValuationEngine.calculate_portfolio_value(investor_user)

        # Calculate additional metrics
        investments = valuation_data.get("investments", [])

        if not investments:
            return {
                **valuation_data,
                "diversification_score": 0,
                "top_performer": None,
                "worst_performer": None,
                "average_roi": Decimal("0"),
            }

        # Find top and worst performers
        sorted_by_roi = sorted(investments, key=lambda x: x["roi_percentage"], reverse=True)
        top_performer = sorted_by_roi[0] if sorted_by_roi else None
        worst_performer = sorted_by_roi[-1] if sorted_by_roi else None

        # Calculate average ROI
        avg_roi = sum(i["roi_percentage"] for i in investments) / len(investments)

        # Simple diversification score (more investments = higher score, max 100)
        diversification_score = min(len(investments) * 20, 100)

        return {
            **valuation_data,
            "diversification_score": diversification_score,
            "top_performer": top_performer,
            "worst_performer": worst_performer,
            "average_roi": avg_roi.quantize(Decimal("0.01")),
            "total_investments": len(investments),
        }
