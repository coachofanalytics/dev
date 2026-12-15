import os
import sys
from decimal import Decimal

import django

# Setup Django environment
sys.path.append(os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402

from payments.models import Wallet, WalletTransferOTP  # noqa: E402
from payments.services.wallet_service import WalletService  # noqa: E402

User = get_user_model()


def verify_mfa_transfer():
    print(">>> STARTING MFA TRANSFER VERIFICATION")

    # 1. Setup Test Users
    user_a, _ = User.objects.get_or_create(
        username="user_a_mfa", defaults={"email": "user_a_mfa@test.com"}
    )
    user_b, _ = User.objects.get_or_create(
        username="user_b_mfa", defaults={"email": "user_b_mfa@test.com"}
    )

    # 2. Setup Wallets
    wallet_a, _ = Wallet.objects.get_or_create(user=user_a, defaults={"balance": Decimal("100.00")})
    wallet_b, _ = Wallet.objects.get_or_create(user=user_b, defaults={"balance": Decimal("50.00")})

    # Reset balances
    wallet_a.balance = Decimal("100.00")
    wallet_a.save()
    wallet_b.balance = Decimal("50.00")
    wallet_b.save()

    print(f"Initial Balances: User A: ${wallet_a.balance}, User B: ${wallet_b.balance}")

    recipient_email = user_b.email
    amount = Decimal("40.00")

    # 3. Generate OTP (Step 1)
    print(f"Initiating transfer: ${amount} to {recipient_email}")
    otp_code = WalletService.generate_transfer_otp(user_a, recipient_email, amount)
    print(f"OTP Generated: {otp_code}")

    # Verify OTP exists in DB
    otp_record = WalletTransferOTP.objects.filter(user=user_a, otp_code=otp_code).first()
    assert otp_record is not None, "OTP not saved in database"
    assert not otp_record.is_used, "OTP marked as used prematurely"

    # 4. Verify OTP (Step 2)
    print("Verifying OTP...")
    is_valid = WalletService.verify_transfer_otp(user_a, otp_code, recipient_email, amount)
    assert is_valid, "OTP verification failed"

    otp_record.refresh_from_db()
    assert otp_record.is_used, "OTP not marked as used after verification"

    # 5. Execute Transfer (Final Step)
    print("Executing transfer...")
    result = WalletService.transfer_funds(wallet_a, wallet_b, amount, "MFA Verified Transfer")

    if result["success"]:
        wallet_a.refresh_from_db()
        wallet_b.refresh_from_db()

        print(f"Final Balances: User A: ${wallet_a.balance}, User B: ${wallet_b.balance}")

        # Verify Balances
        assert wallet_a.balance == Decimal("60.00"), f"User A balance error: {wallet_a.balance}"
        assert wallet_b.balance == Decimal("90.00"), f"User B balance error: {wallet_b.balance}"

        # Verify Transactions
        sender_txn = result["sender_transaction"]
        assert sender_txn.transaction_type == "transfer"
        assert sender_txn.amount == amount

        print("\n>>> MFA TRANSFER VERIFICATION SUCCESSFUL")
    else:
        print("\n>>> MFA TRANSFER VERIFICATION FAILED: Transfer execution failed")


if __name__ == "__main__":
    verify_mfa_transfer()
