"""
Management command to create test accounts for demo/investor presentations.

Creates:
- 3 Business accounts with profiles and investment opportunities
- 1 Investor account with preferences and $100,000 wallet balance
- Investment flow from investor to one business (funds_deposited -> funds_allocated -> active)

Usage:
    python manage.py setup_test_data
    python manage.py setup_test_data --clear  # Remove test data first
"""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

# Test account credentials
TEST_PASSWORD = "Demo@2026!"

BUSINESSES = [
    {
        "username": "savannah_solar",
        "email": "savannah@biasharabridges.com",
        "first_name": "James",
        "last_name": "Mwangi",
        "company_name": "Savannah Solar Energy",
        "industry": "Energy",
        "bio": "Leading provider of affordable solar energy solutions across East Africa. We install solar panels for homes, schools, and small businesses in rural communities.",
        "country": "Kenya",
        "location": "Nairobi, Kenya",
        "phone": "+254700111222",
        "company_size": "11-50",
        "funding_stage": "seed",
        "investment_seeking": Decimal("150000.00"),
        "equity_offered": Decimal("15.00"),
        "annual_revenue": Decimal("85000.00"),
        "founded_date": date(2022, 3, 15),
        "opportunity": {
            "title": "Savannah Solar - Series Seed Round",
            "description": "We are raising $150,000 to expand our solar installation services to 3 new counties in Kenya. Funds will be used for inventory (60%), hiring technicians (25%), and marketing (15%). Current traction: 200+ installations completed, 95% customer satisfaction rate.",
            "amount_seeking": Decimal("150000.00"),
            "minimum_investment": Decimal("5000.00"),
            "equity_percentage": Decimal("15.00"),
            "investment_type": "equity",
            "industry": "Energy",
            "stage": "seed",
        },
    },
    {
        "username": "afri_harvest",
        "email": "afriharvest@biasharabridges.com",
        "first_name": "Grace",
        "last_name": "Ochieng",
        "company_name": "AfriHarvest AgriTech",
        "industry": "Agriculture",
        "bio": "AgriTech platform connecting smallholder farmers with markets, providing real-time crop pricing, logistics coordination, and mobile-based farm management tools.",
        "country": "Kenya",
        "location": "Kisumu, Kenya",
        "phone": "+254700333444",
        "company_size": "1-10",
        "funding_stage": "seed",
        "investment_seeking": Decimal("200000.00"),
        "equity_offered": Decimal("20.00"),
        "annual_revenue": Decimal("45000.00"),
        "founded_date": date(2023, 6, 1),
        "opportunity": {
            "title": "AfriHarvest - Pre-Series A Funding",
            "description": "Seeking $200,000 to scale our AgriTech platform across the Lake Victoria region. Currently serving 1,500+ farmers with our mobile app. Funds will go towards technology development (40%), field operations (35%), and farmer onboarding (25%).",
            "amount_seeking": Decimal("200000.00"),
            "minimum_investment": Decimal("10000.00"),
            "equity_percentage": Decimal("20.00"),
            "investment_type": "equity",
            "industry": "Agriculture",
            "stage": "seed",
        },
    },
    {
        "username": "duka_digital",
        "email": "dukadigital@biasharabridges.com",
        "first_name": "Kevin",
        "last_name": "Njoroge",
        "company_name": "Duka Digital Commerce",
        "industry": "Retail",
        "bio": "E-commerce platform enabling small retailers across Africa to sell online. We provide inventory management, payment processing, and last-mile delivery solutions.",
        "country": "Kenya",
        "location": "Mombasa, Kenya",
        "phone": "+254700555666",
        "company_size": "11-50",
        "funding_stage": "series_a",
        "investment_seeking": Decimal("500000.00"),
        "equity_offered": Decimal("12.00"),
        "annual_revenue": Decimal("320000.00"),
        "founded_date": date(2021, 1, 10),
        "opportunity": {
            "title": "Duka Digital - Series A Round",
            "description": "Raising $500,000 for our Series A to expand to Tanzania and Uganda. 5,000+ active merchants on our platform with 40% month-over-month GMV growth. Funds allocated to: engineering (35%), market expansion (40%), operations (25%).",
            "amount_seeking": Decimal("500000.00"),
            "minimum_investment": Decimal("25000.00"),
            "equity_percentage": Decimal("12.00"),
            "investment_type": "equity",
            "industry": "Retail",
            "stage": "series_a",
        },
    },
]

INVESTOR = {
    "username": "david_investor",
    "email": "investor@biasharabridges.com",
    "first_name": "David",
    "last_name": "Kamau",
    "bio": "Angel investor and serial entrepreneur with 15+ years in East African markets. Focused on technology-enabled businesses solving real problems for African consumers.",
    "country": "Kenya",
    "location": "Nairobi, Kenya",
    "phone": "+254700999888",
    "company_name": "Kamau Capital",
    "job_title": "Managing Partner",
    "industry": "Finance",
    "wallet_balance": Decimal("100000.00"),
    "preferences": {
        "preferred_industries": "Energy & CleanTech, Agriculture & AgriTech, Retail & E-commerce, Technology",
        "preferred_stages": ["seed", "early", "growth"],
        "investment_size": "medium",
        "risk_tolerance": "moderate",
        "preferred_regions": "East Africa",
        "preferred_countries": "Kenya, Tanzania, Uganda, Rwanda",
        "expected_roi": "20-30% annually",
        "investment_horizon": "3-5 years",
        "involvement_level": "Advisory role",
        "receive_opportunity_alerts": True,
        "alert_frequency": "daily",
    },
}


class Command(BaseCommand):
    help = "Set up test data for demo: 3 businesses, 1 investor with $100K, investment flow"

    def add_arguments(self, parser):
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Remove existing test data before creating new",
        )

    def handle(self, *args, **options):
        if options["clear"]:
            self._clear_test_data()

        self.stdout.write("\n" + "=" * 60)
        self.stdout.write("  BIASHARA BRIDGES - TEST DATA SETUP")
        self.stdout.write("=" * 60 + "\n")

        with transaction.atomic():
            business_users = self._create_businesses()
            investor_user = self._create_investor()
            self._create_investment_flow(investor_user, business_users)

        self._print_credentials(business_users, investor_user)

    def _clear_test_data(self):
        self.stdout.write("Clearing existing test data...")
        test_usernames = [b["username"] for b in BUSINESSES] + [INVESTOR["username"]]
        from payments.models import Transaction

        Transaction.objects.filter(user__username__in=test_usernames).delete()
        deleted = User.objects.filter(username__in=test_usernames).delete()
        self.stdout.write(self.style.WARNING(f"Deleted: {deleted}"))

    def _create_businesses(self):
        from accounts.models import Category
        from marketplace.models import BusinessProfile, InvestmentOpportunity
        from onboarding.models import OnboardingProgress

        business_cat = Category.objects.get(slug="business")
        users = []

        for biz in BUSINESSES:
            if User.objects.filter(username=biz["username"]).exists():
                self.stdout.write(
                    self.style.WARNING(f"  Skipping {biz['username']} - already exists")
                )
                users.append(User.objects.get(username=biz["username"]))
                continue

            # Create user
            user = User.objects.create_user(
                username=biz["username"],
                email=biz["email"],
                password=TEST_PASSWORD,
                first_name=biz["first_name"],
                last_name=biz["last_name"],
                is_active=True,
            )

            # Update profile (auto-created by signal)
            profile = user.profile
            profile.category = business_cat
            profile.company_name = biz["company_name"]
            profile.industry = biz["industry"]
            profile.bio = biz["bio"]
            profile.country = biz["country"]
            profile.location = biz["location"]
            profile.phone = biz["phone"]
            profile.gdpr_consent = True
            profile.gdpr_consent_date = timezone.now()
            profile.save()

            # Create or update business profile
            bp, _ = BusinessProfile.objects.update_or_create(
                user=user,
                defaults={
                    "company_name": biz["company_name"],
                    "industry": biz["industry"],
                    "company_size": biz["company_size"],
                    "funding_stage": biz["funding_stage"],
                    "investment_seeking": biz["investment_seeking"],
                    "equity_offered": biz["equity_offered"],
                    "annual_revenue": biz["annual_revenue"],
                    "founded_date": biz["founded_date"],
                },
            )

            # Create investment opportunity
            opp_data = biz["opportunity"]
            InvestmentOpportunity.objects.create(
                business=user,
                title=opp_data["title"],
                description=opp_data["description"],
                amount_seeking=opp_data["amount_seeking"],
                minimum_investment=opp_data["minimum_investment"],
                equity_percentage=opp_data["equity_percentage"],
                investment_type=opp_data["investment_type"],
                industry=opp_data["industry"],
                stage=opp_data["stage"],
                status="open",
                deadline=date.today() + timedelta(days=90),
            )

            # Mark onboarding complete
            onboarding, _ = OnboardingProgress.objects.get_or_create(user=user)
            onboarding.email_verified = True
            onboarding.category_selected = True
            onboarding.profile_completed = True
            onboarding.completed_at = timezone.now()
            onboarding.save()

            # Create wallet
            from payments.models import Wallet

            Wallet.objects.get_or_create(user=user, defaults={"balance": Decimal("0.00")})

            users.append(user)
            self.stdout.write(
                self.style.SUCCESS(f'  Created business: {biz["company_name"]} ({biz["username"]})')
            )

        return users

    def _create_investor(self):
        from accounts.models import Category, InvestmentPreferences
        from onboarding.models import OnboardingProgress
        from payments.models import Transaction, Wallet

        inv = INVESTOR

        if User.objects.filter(username=inv["username"]).exists():
            self.stdout.write(self.style.WARNING(f"  Skipping {inv['username']} - already exists"))
            return User.objects.get(username=inv["username"])

        investor_cat = Category.objects.get(slug="investor")

        # Create user
        user = User.objects.create_user(
            username=inv["username"],
            email=inv["email"],
            password=TEST_PASSWORD,
            first_name=inv["first_name"],
            last_name=inv["last_name"],
            is_active=True,
        )

        # Update profile
        profile = user.profile
        profile.category = investor_cat
        profile.bio = inv["bio"]
        profile.country = inv["country"]
        profile.location = inv["location"]
        profile.phone = inv["phone"]
        profile.company_name = inv["company_name"]
        profile.job_title = inv["job_title"]
        profile.industry = inv["industry"]
        profile.gdpr_consent = True
        profile.gdpr_consent_date = timezone.now()
        profile.save()

        # Create investment preferences
        prefs = inv["preferences"]
        InvestmentPreferences.objects.create(
            user=user,
            preferred_industries=prefs["preferred_industries"],
            preferred_stages=prefs["preferred_stages"],
            investment_size=prefs["investment_size"],
            risk_tolerance=prefs["risk_tolerance"],
            preferred_regions=prefs["preferred_regions"],
            preferred_countries=prefs["preferred_countries"],
            expected_roi=prefs["expected_roi"],
            investment_horizon=prefs["investment_horizon"],
            involvement_level=prefs["involvement_level"],
            receive_opportunity_alerts=prefs["receive_opportunity_alerts"],
            alert_frequency=prefs["alert_frequency"],
        )

        # Mark onboarding complete
        onboarding, _ = OnboardingProgress.objects.get_or_create(user=user)
        onboarding.email_verified = True
        onboarding.category_selected = True
        onboarding.profile_completed = True
        onboarding.completed_at = timezone.now()
        onboarding.save()

        # Create wallet with $100,000
        wallet, _ = Wallet.objects.get_or_create(
            user=user, defaults={"balance": inv["wallet_balance"]}
        )
        if wallet.balance < inv["wallet_balance"]:
            wallet.balance = inv["wallet_balance"]
            wallet.save()

        # Record the deposit transaction
        Transaction.objects.create(
            user=user,
            wallet=wallet,
            amount=inv["wallet_balance"],
            transaction_type="deposit",
            payment_gateway="manual",
            status="completed",
            gateway_transaction_id="SEED-FUND-DEMO-001",
            metadata={
                "note": "Demo seed funding for investor testing",
                "source": "setup_test_data",
            },
        )

        self.stdout.write(
            self.style.SUCCESS(
                f'  Created investor: {inv["first_name"]} {inv["last_name"]} ({inv["username"]}) - Wallet: ${inv["wallet_balance"]:,.2f}'
            )
        )

        return user

    def _create_investment_flow(self, investor_user, business_users):
        """Create a complete investment from investor into the first business (Savannah Solar)."""
        from marketplace.models import EquityPosition, Investment, InvestmentOpportunity
        from payments.models import Transaction, Wallet
        from payments.services.allocation_service import AllocationService

        if not business_users:
            self.stdout.write(self.style.WARNING("  No businesses to invest in"))
            return

        target_business = business_users[0]  # Savannah Solar
        opportunity = InvestmentOpportunity.objects.filter(
            business=target_business, status="open"
        ).first()

        if not opportunity:
            self.stdout.write(self.style.WARNING("  No open opportunity found"))
            return

        # Check if investment already exists
        existing = Investment.objects.filter(
            investor=investor_user, opportunity=opportunity
        ).first()
        if existing:
            self.stdout.write(
                self.style.WARNING(f"  Investment already exists (status: {existing.status})")
            )
            return

        investment_amount = Decimal("50000.00")
        equity_pct = (
            investment_amount / opportunity.amount_seeking
        ) * opportunity.equity_percentage

        self.stdout.write("\n  --- Investment Flow ---")
        self.stdout.write(f"  Investor: {investor_user.get_full_name()}")
        self.stdout.write(f"  Business: {target_business.get_full_name()} ({opportunity.title})")
        self.stdout.write(f"  Amount: ${investment_amount:,.2f}")
        self.stdout.write(f"  Equity: {equity_pct:.2f}%")

        # Step 1: Create investment (pending_approval)
        investment = Investment.objects.create(
            investor=investor_user,
            business=target_business,
            opportunity=opportunity,
            amount=investment_amount,
            equity_percentage=equity_pct,
            status="pending_approval",
            notes="Demo investment for platform testing",
        )
        self.stdout.write("  [1] Investment created - pending_approval")

        # Step 2: Business approves
        investment.status = "approved"
        investment.approval_date = timezone.now()
        investment.save()
        self.stdout.write("  [2] Business approved")

        # Step 3: Contract signed
        investment.status = "contract_signed"
        investment.signed_date = timezone.now()
        investment.save()
        self.stdout.write("  [3] Contract signed")

        # Step 4: Investor deposits funds (debit investor wallet)
        investor_wallet = Wallet.objects.get(user=investor_user)
        investor_wallet.debit(investment_amount)

        Transaction.objects.create(
            user=investor_user,
            wallet=investor_wallet,
            amount=investment_amount,
            transaction_type="transfer",
            payment_gateway="wallet",
            status="completed",
            gateway_transaction_id=f"INV-DEPOSIT-{investment.id}",
            metadata={
                "investment_id": investment.id,
                "business": target_business.username,
                "note": "Investment deposit",
            },
        )

        investment.status = "funds_deposited"
        investment.funded_date = timezone.now()
        investment.save()
        self.stdout.write(
            f"  [4] Funds deposited - Investor wallet: ${investor_wallet.balance:,.2f}"
        )

        # Step 5: Execute allocation (80/10/10)
        try:
            result = AllocationService.execute_allocation(investment, investor_user)
            breakdown = result["breakdown"]

            biz_amt = breakdown["breakdown"]["business_operational"]
            tax_amt = breakdown["breakdown"]["tax_obligations"]
            bb_amt = breakdown["breakdown"]["biashara_bridges_total"]

            self.stdout.write("  [5] Funds allocated (80/10/10):")
            self.stdout.write(f"      Business receives: ${biz_amt:,.2f} (80%)")
            self.stdout.write(f"      Biashara Bridges:  ${bb_amt:,.2f} (10%)")
            self.stdout.write(f"      Tax obligations:   ${tax_amt:,.2f} (10%)")

            bb_details = breakdown["biashara_bridges_details"]
            self.stdout.write("      BB Breakdown:")
            self.stdout.write(f'        Finders fee:       ${bb_details["finders_fee"]:,.2f} (2%)')
            self.stdout.write(
                f'        Capacity building: ${bb_details["capacity_building"]:,.2f} (3%)'
            )
            self.stdout.write(
                f'        Board oversight:   ${bb_details["board_oversight"]:,.2f} (2%)'
            )
            self.stdout.write(
                f'        Equity cushion:    ${bb_details["equity_cushion"]:,.2f} (3%)'
            )
        except Exception as e:
            # If allocation service has issues (e.g., tax service), do manual allocation
            self.stdout.write(self.style.WARNING(f"  AllocationService error: {e}"))
            self.stdout.write("  Performing manual allocation...")

            biz_amt = investment_amount * Decimal("0.80")
            bb_amt = investment_amount * Decimal("0.10")
            tax_amt = investment_amount * Decimal("0.10")

            # Credit business wallet
            biz_wallet, _ = Wallet.objects.get_or_create(
                user=target_business, defaults={"balance": Decimal("0.00")}
            )
            biz_wallet.credit(biz_amt)

            Transaction.objects.create(
                user=target_business,
                wallet=biz_wallet,
                amount=biz_amt,
                transaction_type="deposit",
                payment_gateway="manual",
                status="completed",
                gateway_transaction_id=f"ALLOC-{investment.id}",
                metadata={"investment_id": investment.id, "type": "business_operational"},
            )

            investment.status = "funds_allocated"
            investment.save()

            self.stdout.write("  [5] Funds allocated (manual 80/10/10):")
            self.stdout.write(f"      Business receives: ${biz_amt:,.2f} (80%)")
            self.stdout.write(f"      Biashara Bridges:  ${bb_amt:,.2f} (10%)")
            self.stdout.write(f"      Tax obligations:   ${tax_amt:,.2f} (10%)")

        # Step 6: Mark as active
        investment.status = "active"
        investment.save()
        self.stdout.write("  [6] Investment marked as active")

        # Step 7: Create equity positions
        EquityPosition.objects.get_or_create(
            business=target_business,
            holder_user=investor_user,
            source_investment=investment,
            defaults={
                "holder_name": investor_user.get_full_name(),
                "holder_type": "investor",
                "percentage": equity_pct,
                "notes": f"Equity from ${investment_amount:,.2f} investment",
            },
        )

        # BB equity cushion position (3%)
        EquityPosition.objects.get_or_create(
            business=target_business,
            holder_name="Biashara Bridges",
            holder_type="platform",
            source_investment=investment,
            defaults={
                "percentage": Decimal("3.00"),
                "notes": "Equity cushion reserve from investment allocation",
            },
        )

        # Business/Founder retains remaining equity
        total_allocated = equity_pct + Decimal("3.00")
        founder_equity = Decimal("100.00") - total_allocated
        EquityPosition.objects.get_or_create(
            business=target_business,
            holder_user=target_business,
            holder_type="business",
            defaults={
                "holder_name": target_business.get_full_name(),
                "percentage": founder_equity,
                "notes": "Founder equity",
            },
        )

        self.stdout.write("  [7] Equity positions created:")
        self.stdout.write(f"      {investor_user.get_full_name()}: {equity_pct:.2f}%")
        self.stdout.write("      Biashara Bridges: 3.00%")
        self.stdout.write(
            f"      Founder ({target_business.get_full_name()}): {founder_equity:.2f}%"
        )

        # Refresh balances for display
        investor_wallet.refresh_from_db()
        biz_wallet = Wallet.objects.get(user=target_business)

        self.stdout.write("\n  --- Final Balances ---")
        self.stdout.write(f"  Investor wallet: ${investor_wallet.balance:,.2f}")
        self.stdout.write(f"  Business wallet: ${biz_wallet.balance:,.2f}")

    def _print_credentials(self, business_users, investor_user):
        self.stdout.write("\n" + "=" * 60)
        self.stdout.write("  TEST ACCOUNT CREDENTIALS")
        self.stdout.write("=" * 60)
        self.stdout.write(f"  Password for all accounts: {TEST_PASSWORD}")
        self.stdout.write("-" * 60)

        self.stdout.write("\n  BUSINESSES:")
        for i, user in enumerate(business_users):
            biz = BUSINESSES[i]
            self.stdout.write(f'    {i+1}. {biz["company_name"]}')
            self.stdout.write(f'       Username: {biz["username"]}')
            self.stdout.write(f'       Email:    {biz["email"]}')
            self.stdout.write(f'       Industry: {biz["industry"]}')
            self.stdout.write(f'       Seeking:  ${biz["investment_seeking"]:,.2f}')
            self.stdout.write("")

        inv = INVESTOR
        self.stdout.write("  INVESTOR:")
        self.stdout.write(f'    {inv["first_name"]} {inv["last_name"]} ({inv["company_name"]})')
        self.stdout.write(f'       Username: {inv["username"]}')
        self.stdout.write(f'       Email:    {inv["email"]}')
        self.stdout.write(f'       Wallet:   ${inv["wallet_balance"]:,.2f}')
        self.stdout.write("")
        self.stdout.write("=" * 60)
        self.stdout.write("")
