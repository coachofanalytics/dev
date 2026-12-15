from decimal import Decimal

from django.contrib.auth.models import User

from marketplace.models import BusinessProfile, Investment, InvestmentOpportunity
from payments.services.roi_service import ROIService


def verify_roi():
    print(">>> VERIFYING ROI LOGIC")

    # 1. Setup Test Data
    print("1. Setting up investment data...")
    investor, _ = User.objects.get_or_create(username="investor_roi")
    business, _ = User.objects.get_or_create(username="business_roi")

    # Ensure Business Profile
    BusinessProfile.objects.update_or_create(
        user=business,
        defaults={
            "company_name": "ROI Test Corp",
            "industry": "Tech",
            "investment_seeking": 1000000,
            "equity_offered": 10,
            # Implicit valuation: 10M
        },
    )

    opp, _ = InvestmentOpportunity.objects.get_or_create(
        business=business,
        title="Global Tech Expansion",
        defaults={
            "amount_seeking": 1000000,
            "minimum_investment": 1000,
            "equity_percentage": 10,
            "industry": "Tech",
            "description": "test",
        },
    )

    # Investment: 100k for 1% (Valuation 10M)
    inv = Investment.objects.create(
        investor=investor,
        business=business,
        opportunity=opp,
        amount=Decimal("100000.00"),
        equity_percentage=Decimal("1.00"),
        status="active",
    )

    # 2. Test Current Value (Baseline)
    print("\n2. Testing Baseline ROI...")
    curr_val = ROIService.calculate_current_value(inv)
    roi_pct = ROIService.calculate_roi_percentage(inv)

    print(f"   Invested: {inv.amount}")
    print(f"   Current Value: {curr_val} (Expected: 100000.00)")
    print(f"   ROI %: {roi_pct}% (Expected: 0.00%)")

    if roi_pct != Decimal("0.00"):
        print("FAIL: Baseline ROI should be 0%")
        return

    # 3. Test Projections
    print("\n3. Testing Growth Projections (20% CAGR)...")
    projections = ROIService.project_equity_growth(inv, years=3, yearly_growth_rate=0.20)

    for p in projections:
        print(f"   Year {p['year']}: Val=${p['projected_value']}, ROI={p['roi']}%")

    # Validation: Year 1 should be 120,000
    if projections[0]["projected_value"] != Decimal("120000.00"):
        print("FAIL: Year 1 projection math error")
        return

    # Validation: Year 3 should be 100k * 1.2^3 = 172,800
    if projections[2]["projected_value"] != Decimal("172800.00"):
        print(f"FAIL: Year 3 projection math error. Got {projections[2]['projected_value']}")
        return

    print("PASS: Projections accurate")

    print("\n>>> ROI VERIFICATION COMPLETE")


if __name__ == "__main__":
    verify_roi()
