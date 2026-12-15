"""
DRF Serializers for the payments module.
Provides API serialization for wallet, transaction, and subscription data.
"""

from rest_framework import serializers

from .models import Invoice, SubscriptionPlan, Transaction, UserSubscription, Wallet


class WalletSerializer(serializers.ModelSerializer):
    """Serializer for Wallet model."""

    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = Wallet
        fields = ["id", "username", "balance", "currency", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "username", "balance", "created_at", "updated_at"]


class TransactionSerializer(serializers.ModelSerializer):
    """Serializer for Transaction model."""

    transaction_type_display = serializers.CharField(
        source="get_transaction_type_display", read_only=True
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    gateway_display = serializers.CharField(source="get_payment_gateway_display", read_only=True)

    class Meta:
        model = Transaction
        fields = [
            "id",
            "transaction_id",
            "transaction_type",
            "transaction_type_display",
            "amount",
            "currency",
            "payment_gateway",
            "gateway_display",
            "gateway_transaction_id",
            "status",
            "status_display",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "transaction_id", "created_at", "updated_at"]


class SubscriptionPlanSerializer(serializers.ModelSerializer):
    """Serializer for SubscriptionPlan model."""

    class Meta:
        model = SubscriptionPlan
        fields = [
            "id",
            "name",
            "slug",
            "description",
            "price",
            "duration_days",
            "features",
            "is_active",
            "is_featured",
            "billing_period",
        ]
        read_only_fields = ["id", "slug"]


class UserSubscriptionSerializer(serializers.ModelSerializer):
    """Serializer for UserSubscription model."""

    plan_name = serializers.CharField(source="plan.name", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    days_remaining = serializers.IntegerField(read_only=True)

    class Meta:
        model = UserSubscription
        fields = [
            "id",
            "plan",
            "plan_name",
            "status",
            "status_display",
            "start_date",
            "end_date",
            "auto_renew",
            "payment_method",
            "days_remaining",
            "created_at",
        ]
        read_only_fields = ["id", "start_date", "end_date", "created_at", "days_remaining"]


class InvoiceSerializer(serializers.ModelSerializer):
    """Serializer for Invoice model."""

    status_display = serializers.CharField(source="get_status_display", read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id",
            "invoice_number",
            "amount",
            "currency",
            "status",
            "status_display",
            "due_date",
            "paid_date",
            "description",
            "is_overdue",
            "created_at",
        ]
        read_only_fields = ["id", "invoice_number", "created_at", "is_overdue"]
