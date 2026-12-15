from decimal import Decimal
from typing import Any, Dict

from django.db import transaction as db_transaction

from ..models import Transaction, Wallet


class WalletService:
    """Service for managing wallet operations"""

    @staticmethod
    def credit_wallet(
        wallet: Wallet, amount: Decimal, transaction_type: str, metadata: Dict[str, Any] = None
    ) -> Transaction:
        """
        Credit amount to wallet and create transaction record.

        Args:
            wallet: Wallet instance
            amount: Amount to credit
            transaction_type: Type of transaction
            metadata: Additional transaction data

        Returns:
            Transaction instance
        """
        with db_transaction.atomic():
            wallet.credit(amount)

            trans = Transaction.objects.create(
                user=wallet.user,
                wallet=wallet,
                transaction_type=transaction_type,
                amount=amount,
                currency=wallet.currency,
                payment_gateway="wallet",
                status="completed",
                metadata=metadata or {},
            )

            return trans

    @staticmethod
    def debit_wallet(
        wallet: Wallet, amount: Decimal, transaction_type: str, metadata: Dict[str, Any] = None
    ) -> Transaction:
        """
        Debit amount from wallet and create transaction record.

        Args:
            wallet: Wallet instance
            amount: Amount to debit
            transaction_type: Type of transaction
            metadata: Additional transaction data

        Returns:
            Transaction instance
        """
        with db_transaction.atomic():
            # debit() checks the balance again on the locked row, so its answer decides.
            if not wallet.debit(amount):
                raise ValueError("Insufficient wallet balance")

            trans = Transaction.objects.create(
                user=wallet.user,
                wallet=wallet,
                transaction_type=transaction_type,
                amount=amount,
                currency=wallet.currency,
                payment_gateway="wallet",
                status="completed",
                metadata=metadata or {},
            )

            return trans

    @staticmethod
    def get_balance(wallet: Wallet) -> Decimal:
        """Get current wallet balance"""
        return wallet.balance

    @staticmethod
    def check_sufficient_balance(wallet: Wallet, amount: Decimal) -> bool:
        """Check if wallet has sufficient balance"""
        return wallet.has_sufficient_balance(amount)

    @staticmethod
    def transfer_funds(
        sender_wallet: Wallet, recipient_wallet: Wallet, amount: Decimal, note: str = None
    ) -> Dict[str, Any]:
        """
        Transfer funds between two wallets atomically.
        """
        with db_transaction.atomic():
            if sender_wallet.pk == recipient_wallet.pk:
                raise ValueError("You cannot transfer money to yourself")
            if sender_wallet.currency != recipient_wallet.currency:
                raise ValueError("The two wallets use different currencies")
            # Lock both wallets, always in the same order so two opposite transfers cannot deadlock.
            list(
                Wallet.objects.select_for_update()
                .filter(pk__in=[sender_wallet.pk, recipient_wallet.pk])
                .order_by("pk")
            )

            # 1. Debit Sender (refuses when the locked balance is too low)
            if not sender_wallet.debit(amount):
                raise ValueError("Insufficient balance for transfer")
            sender_txn = Transaction.objects.create(
                user=sender_wallet.user,
                wallet=sender_wallet,
                transaction_type="transfer",
                amount=amount,
                currency=sender_wallet.currency,
                payment_gateway="wallet",
                status="completed",
                metadata={
                    "action": "sent",
                    "recipient_id": recipient_wallet.user.id,
                    "recipient_email": recipient_wallet.user.email,
                    "note": note,
                },
            )

            # 2. Credit Recipient
            recipient_wallet.credit(amount)
            recipient_txn = Transaction.objects.create(
                user=recipient_wallet.user,
                wallet=recipient_wallet,
                transaction_type="transfer",
                amount=amount,
                currency=recipient_wallet.currency,
                payment_gateway="wallet",
                status="completed",
                metadata={
                    "action": "received",
                    "sender_id": sender_wallet.user.id,
                    "sender_email": sender_wallet.user.email,
                    "note": note,
                },
            )

            # 3. Log Activity
            from ..models import WalletActivityLog

            WalletActivityLog.objects.create(
                user=sender_wallet.user,
                wallet=sender_wallet,
                action_type="transfer",
                description=f"Sent ${amount} to {recipient_wallet.user.email}",
            )
            WalletActivityLog.objects.create(
                user=recipient_wallet.user,
                wallet=recipient_wallet,
                action_type="transfer",
                description=f"Received ${amount} from {sender_wallet.user.email}",
            )

            return {
                "success": True,
                "sender_transaction": sender_txn,
                "recipient_transaction": recipient_txn,
            }

    @staticmethod
    def generate_transfer_otp(user, recipient_email: str, amount: Decimal) -> str:
        """
        Generate a 6-digit OTP for a transfer and send it to the user.
        """
        import secrets
        from datetime import timedelta

        from django.utils import timezone

        from ..models import WalletTransferOTP
        from .notification_service import PaymentNotificationService

        # Generate 6-digit code
        otp_code = f"{secrets.randbelow(10**6):06d}"

        # A new code replaces any earlier one
        WalletTransferOTP.objects.filter(user=user, is_used=False).update(is_used=True)

        # Set expiry to 10 minutes
        expires_at = timezone.now() + timedelta(minutes=10)

        # Save OTP
        WalletTransferOTP.objects.create(
            user=user,
            otp_code=otp_code,
            recipient_email=recipient_email,
            amount=amount,
            expires_at=expires_at,
        )

        # Send Email
        PaymentNotificationService.send_transfer_otp(
            user=user, otp_code=otp_code, amount=amount, recipient_email=recipient_email
        )

        return otp_code

    @staticmethod
    def verify_transfer_otp(user, otp_code: str, recipient_email: str, amount: Decimal) -> bool:
        """
        Verify the provided OTP. The code is cancelled after MAX_ATTEMPTS wrong answers.
        """
        from django.utils import timezone
        from django.utils.crypto import constant_time_compare

        from ..models import WalletTransferOTP

        with db_transaction.atomic():
            otp = (
                WalletTransferOTP.objects.select_for_update()
                .filter(
                    user=user,
                    recipient_email=recipient_email,
                    amount=amount,
                    is_used=False,
                    expires_at__gt=timezone.now(),
                )
                .first()
            )
            if otp is None:
                return False
            if constant_time_compare(otp.otp_code, otp_code):
                otp.mark_as_used()
                return True
            otp.failed_attempts += 1
            if otp.failed_attempts >= WalletTransferOTP.MAX_ATTEMPTS:
                otp.is_used = True
            otp.save(update_fields=["failed_attempts", "is_used"])
            return False

    @staticmethod
    def has_usable_transfer_otp(user, recipient_email: str, amount: Decimal) -> bool:
        """False once the code has expired or was cancelled after too many wrong answers."""
        from django.utils import timezone

        from ..models import WalletTransferOTP

        return WalletTransferOTP.objects.filter(
            user=user,
            recipient_email=recipient_email,
            amount=amount,
            is_used=False,
            expires_at__gt=timezone.now(),
        ).exists()
