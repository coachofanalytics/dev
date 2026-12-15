import os
import sys
from decimal import Decimal

import django

# Setup Django environment
sys.path.append(os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402

from payments.models import Wallet, WalletActivityLog  # noqa: E402
from payments.services.wallet_service import WalletService  # noqa: E402

User = get_user_model()


def verify_p2p_transfer():
    print(">>> STARTING P2P TRANSFER VERIFICATION")

    # 1. Setup Test Users
    user_a, _ = User.objects.get_or_create(username="user_a", defaults={"email": "user_a@test.com"})
    user_b, _ = User.objects.get_or_create(username="user_b", defaults={"email": "user_b@test.com"})

    # 2. Setup Wallets and initial balances
    wallet_a, _ = Wallet.objects.get_or_create(user=user_a, defaults={"balance": Decimal("100.00")})
    wallet_b, _ = Wallet.objects.get_or_create(user=user_b, defaults={"balance": Decimal("50.00")})

    # Reset balances for consistent testing
    wallet_a.balance = Decimal("100.00")
    wallet_a.save()
    wallet_b.balance = Decimal("50.00")
    wallet_b.save()

    print(f"Initial Balances: User A: ${wallet_a.balance}, User B: ${wallet_b.balance}")

    # 3. Perform Transfer
    transfer_amount = Decimal("30.00")
    note = "Testing P2P transfer"

    print(f"Transferring ${transfer_amount} from User A to User B...")

    try:
        result = WalletService.transfer_funds(wallet_a, wallet_b, transfer_amount, note)

        if result["success"]:
            # Refresh wallets
            wallet_a.refresh_from_db()
            wallet_b.refresh_from_db()

            print(f"Final Balances: User A: ${wallet_a.balance}, User B: ${wallet_b.balance}")

            # Verify Balances
            assert wallet_a.balance == Decimal("70.00"), f"User A balance wrong: {wallet_a.balance}"
            assert wallet_b.balance == Decimal("80.00"), f"User B balance wrong: {wallet_b.balance}"

            # Verify Transactions
            sender_txn = result["sender_transaction"]
            recipient_txn = result["recipient_transaction"]

            assert sender_txn.transaction_type == "transfer"
            assert sender_txn.amount == transfer_amount
            assert sender_txn.user == user_a
            assert sender_txn.metadata["action"] == "sent"

            assert recipient_txn.transaction_type == "transfer"
            assert recipient_txn.amount == transfer_amount
            assert recipient_txn.user == user_b
            assert recipient_txn.metadata["action"] == "received"

            # Verify Activity Logs
            logs_a = WalletActivityLog.objects.filter(user=user_a, action_type="transfer").first()
            logs_b = WalletActivityLog.objects.filter(user=user_b, action_type="transfer").first()

            assert logs_a is not None
            assert logs_b is not None
            print(f"Activity Log A: {logs_a.description}")
            print(f"Activity Log B: {logs_b.description}")

            print("\n>>> P2P TRANSFER VERIFICATION SUCCESSFUL")

    except Exception as e:
        print(f"\n>>> P2P TRANSFER VERIFICATION FAILED: {str(e)}")
        raise e


if __name__ == "__main__":
    verify_p2p_transfer()
