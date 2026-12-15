from decimal import Decimal

from django.contrib.auth.models import User

from marketplace.models import Investment, InvestmentOpportunity
from payments.models import SegregatedFundsLedger, Wallet
from payments.services.allocation_service import AllocationService

# Setup Django environment
# os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
# django.setup()


def verify_allocation():
    print(">>> VERIFYING ALLOCATION LOGIC (80/10/10)")

    # 1. Setup Test Data
    print("1. Setting up test data...")
    admin_user, _ = User.objects.get_or_create(username="admin_alloc")
    investor, _ = User.objects.get_or_create(username="investor_alloc")
    business, _ = User.objects.get_or_create(username="business_alloc")

    # Ensure business wallet is fresh or known
    Wallet.objects.filter(user=business).delete()

    # Create Opp & Investment
    opp, _ = InvestmentOpportunity.objects.get_or_create(
        business=business,
        title="Allocation Test Opp",
        defaults={
            "amount_seeking": 1000000,
            "minimum_investment": 1000,
            "equity_percentage": 10,
            "industry": "Tech",
            "description": "test",
        },
    )

    investment = Investment.objects.create(
        investor=investor,
        business=business,
        opportunity=opp,
        amount=Decimal("1000000.00"),  # 1 Million
        equity_percentage=Decimal("10.00"),
        status="funds_deposited",
    )

    # 2. Test Calculation Math
    print("\n2. Testing Math Calculation (1,000,000)...")
    calc = AllocationService.calculate_allocation(investment.amount)

    bk = calc["breakdown"]
    bb_bk = calc["biashara_bridges_details"]

    print(f"   Business (80%): {bk['business_operational']} (Exp: 800000.00)")
    print(f"   Tax (10%):      {bk['tax_obligations']} (Exp: 100000.00)")
    print(f"   BB Total (10%): {bk['biashara_bridges_total']} (Exp: 100000.00)")

    if bk["business_operational"] != Decimal("800000.00"):
        print("FAIL: Business Calc Method")
        return

    print("\n   BB Breakdown check:")
    print(f"     Finders (2%):   {bb_bk['finders_fee']} (Exp: 20000.00)")
    print(f"     Capacity (3%):  {bb_bk['capacity_building']} (Exp: 30000.00)")
    print(f"     Board (2%):     {bb_bk['board_oversight']} (Exp: 20000.00)")
    print(f"     Equity (3%):    {bb_bk['equity_cushion']} (Exp: 30000.00)")

    # Check sum
    bb_sum = sum(bb_bk.values())
    print(f"     Sum Check:      {bb_sum} == {bk['biashara_bridges_total']}")
    if bb_sum != bk["biashara_bridges_total"]:
        print("FAIL: Sum Mismatch")
        return

    # 3. Test Execution
    print("\n3. Testing Execution (Transactions)...")
    res = AllocationService.execute_allocation(investment, admin_user)

    if not res["success"]:
        print(f"FAIL: Execution returned False. {res}")
        return

    # 4. Verify Business Wallet
    try:
        w = Wallet.objects.get(user=business)
        print(f"   Business Wallet Balance: {w.balance}")
        if w.balance == Decimal("800000.00"):
            print("PASS: Business Wallet Credited Correctly")
        else:
            print(f"FAIL: Business Wallet has {w.balance}, expected 800000.00")
            # Note: if test runs multiple times without cleanup, this might fail unless we deleted wallet above
    except Wallet.DoesNotExist:
        print("FAIL: Business Wallet not found")

    # 5. Verify Ledger Entries
    print("\n   Verifying Ledger Entries:")
    entries = SegregatedFundsLedger.objects.filter(metadata__investment_id=investment.id)
    print(f"   Found {entries.count()} ledger entries.")

    for e in entries:
        print(f"     - {e.description}: {e.amount} ({e.fund_type})")

    if entries.count() == 5:  # 1 Tax + 4 BB
        print("PASS: Correct number of ledger entries")
    else:
        print(f"FAIL: Expected 5 ledger entries, found {entries.count()}")

    print("\n>>> ALLOCATION VERIFICATION COMPLETE")


if __name__ == "__main__":
    verify_allocation()
