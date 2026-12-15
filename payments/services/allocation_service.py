from decimal import Decimal

from django.db import transaction

from payments.models import SegregatedFundsLedger, Transaction, Wallet


class AllocationService:
    """
    Service to handle the distribution of investment funds according to the
    specified 80/10/10 split.

    Logic:
    - 80% -> Business/Company (Operational Funds)
    - 10% -> Biashara Bridges (Fees & Allocations)
        - 2% Finders/Facilitation Fee
        - 3% Commission on Performance (Capacity Building)
        - 2% Board Membership (Oversight)
        - 3% Equity/Cushion Reserve
    - 10% -> Tax/Revenue Obligations
    """

    # Main Splits
    BUSINESS_PERCENTAGE = Decimal("0.80")
    BB_PERCENTAGE = Decimal("0.10")
    TAX_PERCENTAGE = Decimal("0.10")

    # Biashara Bridges Breakdown (Percentages of the TOTAL amount)
    BB_BREAKDOWN = {
        "finders_fee": Decimal("0.02"),
        "capacity_building": Decimal("0.03"),
        "board_oversight": Decimal("0.02"),
        "equity_cushion": Decimal("0.03"),
    }

    @classmethod
    def calculate_allocation(cls, amount, user=None):
        """
        Calculate the exact amounts for each bucket without performing transactions.

        Args:
            amount (Decimal): Total investment amount

        Returns:
            dict: Detailed breakdown of allocations
        """
        amount = Decimal(str(amount))

        from compliance.services.tax_service import TaxService

        # 1. Calculate Tax based on Jurisdiction
        # We assume the tax burden falls on the Gross Amount before other splits,
        # or we treat it as a deduction from the Business portion.
        # Strategy:
        # - BB Fees are fixed (10% of Gross)
        # - Tax is variable (X% of Gross) based on Business Jurisdiction
        # - Business gets the rest.

        # Determine Jurisdiction based on user profile if available
        jurisdiction_code = "KE"
        if user:
            jurisdiction_code = TaxService.get_jurisdiction_for_user(user)

        tax_amount = TaxService.calculate_tax(amount, jurisdiction_code)

        # 2. Calculate BB Fees (Fixed 10%)
        bb_amount = amount * cls.BB_PERCENTAGE

        # 3. Calculate Business Amount (Remainder)
        business_amount = amount - bb_amount - tax_amount

        if business_amount < 0:
            # Fallback for extreme tax rates: Ensure business gets at least 0, reduce reserves?
            # For now, raise error.
            raise ValueError(f"Tax ({tax_amount}) and Fees ({bb_amount}) exceed Total ({amount})")

        # BB Internal Breakdown (Still needed for the 10% fee pool)
        bb_details = {
            "finders_fee": amount * cls.BB_BREAKDOWN["finders_fee"],
            "capacity_building": amount * cls.BB_BREAKDOWN["capacity_building"],
            "board_oversight": amount * cls.BB_BREAKDOWN["board_oversight"],
            "equity_cushion": amount * cls.BB_BREAKDOWN["equity_cushion"],
        }

        return {
            "total_amount": amount,
            "breakdown": {
                "business_operational": business_amount,
                "biashara_bridges_total": bb_amount,
                "tax_obligations": tax_amount,
            },
            "biashara_bridges_details": bb_details,
        }

    @classmethod
    def execute_allocation(cls, investment, executed_by_user):
        """
        Execute the allocation for a funded investment.
        Moves funds from a holding/escrow state to the respective wallets/ledgers.

        Args:
            investment (Investment): The investment object (must be funded)
            executed_by_user (User): Admin performing the action

        Returns:
            dict: Result summary
        """
        amount = investment.amount
        business_user = investment.business

        # Pass the business user to ensure tax is calculated for their jurisdiction
        breakdown = cls.calculate_allocation(amount, user=business_user)

        business_user = investment.business

        with transaction.atomic():
            # 1. Credit Business Wallet (80%)
            business_amt = breakdown["breakdown"]["business_operational"]
            cls._credit_wallet(
                business_user,
                business_amt,
                f"Investment Allocation: {investment.id} (80%)",
                metadata={"investment_id": investment.id, "type": "business_operational"},
            )
            # Record in ledger for audit trail
            cls._create_ledger_entry(
                "customer",
                "withdrawal",
                business_amt,
                f"Business Operational Capital: {investment.id} (80%)",
                executed_by_user,
                metadata={"investment_id": investment.id, "subtype": "business_operational"},
            )

            # 2. Credit/Log Tax Ledger (10%)
            tax_amt = breakdown["breakdown"]["tax_obligations"]
            cls._create_ledger_entry(
                "reserve",  # Holding taxes in reserve until paid
                "fee_collection",
                tax_amt,
                f"Tax/Revenue Withholding: {investment.id} (10%)",
                executed_by_user,
                metadata={"investment_id": investment.id, "subtype": "tax_withholding"},
            )

            # 3. Credit BB Ledger/Wallets (10% Breakdown)
            bb_details = breakdown["biashara_bridges_details"]

            # 3a. Finders Fee (Operational)
            cls._create_ledger_entry(
                "operational",
                "fee_collection",
                bb_details["finders_fee"],
                f"BB Fee - Finders/Facilitation: {investment.id} (2%)",
                executed_by_user,
                metadata={"investment_id": investment.id, "subtype": "finders_fee"},
            )

            # 3b. Capacity Building (Operational)
            cls._create_ledger_entry(
                "operational",
                "fee_collection",
                bb_details["capacity_building"],
                f"BB Fee - Capacity Building: {investment.id} (3%)",
                executed_by_user,
                metadata={"investment_id": investment.id, "subtype": "capacity_building"},
            )

            # 3c. Board Oversight (Operational or Reserve? Usually Operational/Stipend pool)
            cls._create_ledger_entry(
                "operational",
                "fee_collection",
                bb_details["board_oversight"],
                f"BB Fee - Board Oversight: {investment.id} (2%)",
                executed_by_user,
                metadata={"investment_id": investment.id, "subtype": "board_oversight"},
            )

            # 3d. Equity/Cushion (Reserve/Escrow)
            cls._create_ledger_entry(
                "reserve",
                "fee_collection",
                bb_details["equity_cushion"],
                f"BB Reserve - Equity Cushion: {investment.id} (3%)",
                executed_by_user,
                metadata={
                    "investment_id": investment.id,
                    "subtype": "equity_cushion",
                    "note": "Conditional business cushion",
                },
            )

            # Update Investment Status
            investment.status = "funds_allocated"
            investment.save()

            return {"success": True, "investment_id": investment.id, "breakdown": breakdown}

    @staticmethod
    def _credit_wallet(user, amount, description, metadata=None):
        try:
            wallet = Wallet.objects.get(user=user)
        except Wallet.DoesNotExist:
            wallet = Wallet.objects.create(user=user, balance=Decimal("0.00"))

        wallet.credit(amount)

        # Log Transaction? (Optional, but good for user visibility)
        Transaction.objects.create(
            user=user,
            wallet=wallet,
            amount=amount,
            transaction_type="deposit",  # Or 'allocation'
            payment_gateway="manual",  # Internal transfer
            status="completed",
            gateway_transaction_id=f"ALLOC-{metadata.get('investment_id', 'Unknown')}",
            metadata=metadata or {},
        )

    @staticmethod
    def _create_ledger_entry(fund_type, entry_type, amount, description, user, metadata=None):
        SegregatedFundsLedger.objects.create(
            fund_type=fund_type,
            entry_type=entry_type,
            amount=amount,
            balance_after=Decimal(
                "0.00"
            ),  # In a real system, we'd calc running balance of the *fund type*
            description=description,
            created_by=user,
            metadata=metadata or {},
        )
