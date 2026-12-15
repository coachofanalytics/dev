"""
Financial Analytics Service

Provides:
- Monthly deposits and spending summaries
- Balance change trends
- Transaction analytics
- Admin reporting
- User engagement metrics (login frequency, feature usage, conversion funnels)
- Marketplace analytics (views, saves, applications)
- Portfolio performance tracking
"""

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List

from django.contrib.auth.models import User
from django.db import models as django_models
from django.utils import timezone

from ..models import FinancialAnalytics, PaymentDispute, Transaction, UserSubscription, Wallet

try:
    from audit.models import LoginHistory

    AUDIT_AVAILABLE = True
except ImportError:
    AUDIT_AVAILABLE = False

try:
    from marketplace.models import (
        BusinessProfile,
        Investment,
        InvestmentOpportunity,
        JobApplication,
        JobOpportunity,
        SavedItem,
    )

    MARKETPLACE_AVAILABLE = True
except ImportError:
    MARKETPLACE_AVAILABLE = False

logger = logging.getLogger(__name__)


class FinancialAnalyticsService:
    """
    Service for financial analytics and reporting.
    """

    @classmethod
    def get_user_summary(cls, user: User, days: int = 30) -> Dict[str, Any]:
        """
        Get financial summary for a user.

        Args:
            user: User to get summary for
            days: Number of days to include

        Returns:
            Dictionary with financial summary
        """
        start_date = timezone.now() - timedelta(days=days)

        transactions = Transaction.objects.filter(
            user=user, status="completed", created_at__gte=start_date
        )

        # Calculate deposits
        deposits = transactions.filter(transaction_type="deposit").aggregate(
            total=django_models.Sum("amount"), count=django_models.Count("id")
        )

        # Calculate spending
        spending = transactions.filter(
            transaction_type__in=["subscription_payment", "invoice_payment"]
        ).aggregate(total=django_models.Sum("amount"), count=django_models.Count("id"))

        # Get wallet balance
        try:
            wallet = user.wallet
            current_balance = wallet.balance
        except Wallet.DoesNotExist:
            current_balance = Decimal("0.00")

        return {
            "period_days": days,
            "total_deposits": deposits["total"] or Decimal("0.00"),
            "deposit_count": deposits["count"] or 0,
            "total_spending": spending["total"] or Decimal("0.00"),
            "spending_count": spending["count"] or 0,
            "net_change": (deposits["total"] or Decimal("0.00"))
            - (spending["total"] or Decimal("0.00")),
            "current_balance": current_balance,
            "average_transaction": transactions.aggregate(avg=django_models.Avg("amount"))["avg"]
            or Decimal("0.00"),
        }

    @classmethod
    def get_monthly_breakdown(cls, user: User, months: int = 6) -> List[Dict[str, Any]]:
        """
        Get monthly breakdown of deposits and spending.

        Args:
            user: User to get breakdown for
            months: Number of months to include

        Returns:
            List of monthly summaries
        """
        results = []
        today = timezone.now().date()

        for i in range(months):
            # Calculate month boundaries
            if i == 0:
                month_end = today
            else:
                month_end = date(today.year, today.month, 1) - timedelta(days=1)
                for _ in range(i - 1):
                    month_end = date(month_end.year, month_end.month, 1) - timedelta(days=1)

            month_start = date(month_end.year, month_end.month, 1)

            transactions = Transaction.objects.filter(
                user=user,
                status="completed",
                created_at__date__gte=month_start,
                created_at__date__lte=month_end,
            )

            deposits = transactions.filter(transaction_type="deposit").aggregate(
                total=django_models.Sum("amount")
            )["total"] or Decimal("0.00")

            spending = transactions.filter(
                transaction_type__in=["subscription_payment", "invoice_payment"]
            ).aggregate(total=django_models.Sum("amount"))["total"] or Decimal("0.00")

            results.append(
                {
                    "month": month_start.strftime("%B %Y"),
                    "month_start": month_start,
                    "month_end": month_end,
                    "deposits": deposits,
                    "spending": spending,
                    "net": deposits - spending,
                }
            )

        return results

    @classmethod
    def get_transaction_breakdown_by_type(cls, user: User, days: int = 30) -> Dict[str, Any]:
        """
        Get transaction breakdown by type.
        """
        start_date = timezone.now() - timedelta(days=days)

        transactions = (
            Transaction.objects.filter(user=user, status="completed", created_at__gte=start_date)
            .values("transaction_type")
            .annotate(total=django_models.Sum("amount"), count=django_models.Count("id"))
        )

        return {
            item["transaction_type"]: {"total": item["total"], "count": item["count"]}
            for item in transactions
        }

    @classmethod
    def get_payment_method_breakdown(cls, user: User, days: int = 30) -> Dict[str, Any]:
        """
        Get transaction breakdown by payment method.
        """
        start_date = timezone.now() - timedelta(days=days)

        transactions = (
            Transaction.objects.filter(user=user, status="completed", created_at__gte=start_date)
            .values("payment_gateway")
            .annotate(total=django_models.Sum("amount"), count=django_models.Count("id"))
        )

        return {
            item["payment_gateway"]: {"total": item["total"], "count": item["count"]}
            for item in transactions
        }

    @classmethod
    def calculate_and_store_analytics(
        cls, user: User, period_type: str = "monthly"
    ) -> FinancialAnalytics:
        """
        Calculate and store financial analytics for a user.
        """
        today = timezone.now().date()

        if period_type == "daily":
            period_start = today - timedelta(days=1)
            period_end = today - timedelta(days=1)
        elif period_type == "weekly":
            period_start = today - timedelta(days=7)
            period_end = today - timedelta(days=1)
        else:  # monthly
            period_start = date(today.year, today.month, 1) - timedelta(days=1)
            period_start = date(period_start.year, period_start.month, 1)
            period_end = date(today.year, today.month, 1) - timedelta(days=1)

        transactions = Transaction.objects.filter(
            user=user,
            status="completed",
            created_at__date__gte=period_start,
            created_at__date__lte=period_end,
        )

        deposits = transactions.filter(transaction_type="deposit").aggregate(
            total=django_models.Sum("amount")
        )["total"] or Decimal("0.00")

        spending = transactions.filter(
            transaction_type__in=["subscription_payment", "invoice_payment"]
        ).aggregate(total=django_models.Sum("amount"))["total"] or Decimal("0.00")

        total_count = transactions.count()
        avg_amount = transactions.aggregate(avg=django_models.Avg("amount"))["avg"] or Decimal(
            "0.00"
        )

        # Get wallet balance
        try:
            closing_balance = user.wallet.balance
        except Wallet.DoesNotExist:
            closing_balance = Decimal("0.00")

        opening_balance = closing_balance - deposits + spending

        analytics, created = FinancialAnalytics.objects.update_or_create(
            user=user,
            period_type=period_type,
            period_start=period_start,
            defaults={
                "period_end": period_end,
                "total_deposits": deposits,
                "total_spending": spending,
                "total_transactions": total_count,
                "average_transaction": avg_amount,
                "opening_balance": opening_balance,
                "closing_balance": closing_balance,
            },
        )

        return analytics

    @classmethod
    def get_admin_dashboard_stats(cls) -> Dict[str, Any]:
        """
        Get statistics for admin dashboard.
        """
        today = timezone.now()
        start_of_day = today.replace(hour=0, minute=0, second=0, microsecond=0)
        start_of_week = start_of_day - timedelta(days=today.weekday())
        start_of_month = today.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        # Today's transactions
        today_transactions = Transaction.objects.filter(created_at__gte=start_of_day)
        today_completed = today_transactions.filter(status="completed")
        today_failed = today_transactions.filter(status="failed")

        # This week
        week_transactions = Transaction.objects.filter(created_at__gte=start_of_week)
        week_completed = week_transactions.filter(status="completed")

        # This month
        month_transactions = Transaction.objects.filter(created_at__gte=start_of_month)
        month_completed = month_transactions.filter(status="completed")

        # Active subscriptions
        active_subscriptions = UserSubscription.objects.filter(status="active").count()
        expiring_soon = UserSubscription.objects.filter(
            status="active", end_date__lte=today + timedelta(days=7), end_date__gt=today
        ).count()

        # Disputes
        open_disputes = PaymentDispute.objects.filter(status__in=["open", "under_review"]).count()

        return {
            "today": {
                "total_transactions": today_transactions.count(),
                "completed": today_completed.count(),
                "failed": today_failed.count(),
                "volume": today_completed.aggregate(total=django_models.Sum("amount"))["total"]
                or Decimal("0.00"),
            },
            "this_week": {
                "total_transactions": week_transactions.count(),
                "completed": week_completed.count(),
                "volume": week_completed.aggregate(total=django_models.Sum("amount"))["total"]
                or Decimal("0.00"),
            },
            "this_month": {
                "total_transactions": month_transactions.count(),
                "completed": month_completed.count(),
                "volume": month_completed.aggregate(total=django_models.Sum("amount"))["total"]
                or Decimal("0.00"),
            },
            "subscriptions": {
                "active": active_subscriptions,
                "expiring_soon": expiring_soon,
            },
            "disputes": {
                "open": open_disputes,
            },
        }

    @classmethod
    def get_revenue_by_period(cls, period: str = "daily", count: int = 30) -> List[Dict[str, Any]]:
        """
        Get revenue data for charting.

        Args:
            period: 'daily', 'weekly', or 'monthly'
            count: Number of periods to include
        """
        results = []
        today = timezone.now().date()

        for i in range(count):
            if period == "daily":
                period_end = today - timedelta(days=i)
                period_start = period_end
                label = period_end.strftime("%Y-%m-%d")
            elif period == "weekly":
                period_end = today - timedelta(weeks=i)
                period_start = period_end - timedelta(days=6)
                label = f"Week of {period_start.strftime('%Y-%m-%d')}"
            else:  # monthly
                month_date = today - timedelta(days=30 * i)
                period_start = date(month_date.year, month_date.month, 1)
                if month_date.month == 12:
                    period_end = date(month_date.year + 1, 1, 1) - timedelta(days=1)
                else:
                    period_end = date(month_date.year, month_date.month + 1, 1) - timedelta(days=1)
                label = period_start.strftime("%B %Y")

            revenue = Transaction.objects.filter(
                status="completed",
                transaction_type__in=["subscription_payment", "invoice_payment"],
                created_at__date__gte=period_start,
                created_at__date__lte=period_end,
            ).aggregate(total=django_models.Sum("amount"))["total"] or Decimal("0.00")

            deposits = Transaction.objects.filter(
                status="completed",
                transaction_type="deposit",
                created_at__date__gte=period_start,
                created_at__date__lte=period_end,
            ).aggregate(total=django_models.Sum("amount"))["total"] or Decimal("0.00")

            results.append(
                {
                    "period": label,
                    "period_start": period_start,
                    "period_end": period_end,
                    "revenue": revenue,
                    "deposits": deposits,
                }
            )

        return list(reversed(results))

    @classmethod
    def get_subscription_analytics(cls) -> Dict[str, Any]:
        """
        Get subscription-related analytics.
        """

        total_subscriptions = UserSubscription.objects.count()
        active_subscriptions = UserSubscription.objects.filter(status="active").count()
        cancelled_subscriptions = UserSubscription.objects.filter(status="cancelled").count()
        expired_subscriptions = UserSubscription.objects.filter(status="expired").count()

        # Subscriptions by plan
        by_plan = (
            UserSubscription.objects.filter(status="active")
            .values("plan__name")
            .annotate(count=django_models.Count("id"))
        )

        # Monthly recurring revenue (MRR)
        mrr = UserSubscription.objects.filter(status="active").aggregate(
            total=django_models.Sum("plan__price")
        )["total"] or Decimal("0.00")

        # Churn rate (last 30 days)
        thirty_days_ago = timezone.now() - timedelta(days=30)
        churned = UserSubscription.objects.filter(
            status="cancelled", updated_at__gte=thirty_days_ago
        ).count()

        active_30_days_ago = active_subscriptions + churned
        churn_rate = (churned / active_30_days_ago * 100) if active_30_days_ago > 0 else 0

        return {
            "total": total_subscriptions,
            "active": active_subscriptions,
            "cancelled": cancelled_subscriptions,
            "expired": expired_subscriptions,
            "by_plan": {item["plan__name"]: item["count"] for item in by_plan},
            "mrr": mrr,
            "churn_rate": round(churn_rate, 2),
        }

    # -------------------------------------------------------------------------
    # User Engagement Metrics (Phase 4 - Analytics Quick Wins)
    # -------------------------------------------------------------------------

    @classmethod
    def get_user_engagement_metrics(cls, user: User, days: int = 30) -> Dict[str, Any]:
        """
        Get engagement metrics for a specific user over the given period.

        Tracks:
        - Login frequency and pattern
        - Active days (days with at least one login)
        - Feature usage (pages visited via audit log)
        - Marketplace activity (views, saves, applications)
        - Transaction activity

        Args:
            user: User to analyse
            days: Lookback window in days

        Returns:
            Dictionary of engagement metrics
        """
        since = timezone.now() - timedelta(days=days)
        metrics: Dict[str, Any] = {"period_days": days}

        # --- Login metrics ---
        if AUDIT_AVAILABLE:
            logins = LoginHistory.objects.filter(user=user, login_datetime__gte=since)
            metrics["total_logins"] = logins.count()
            metrics["successful_logins"] = logins.filter(status="success").count()
            # Active days = distinct calendar dates with a login
            login_dates = logins.filter(status="success").values_list("login_datetime", flat=True)
            metrics["active_days"] = len({d.date() for d in login_dates})
            metrics["avg_logins_per_active_day"] = (
                round(metrics["successful_logins"] / metrics["active_days"], 2)
                if metrics["active_days"]
                else 0
            )
        else:
            metrics["total_logins"] = None
            metrics["active_days"] = None

        # --- Transaction activity ---
        transactions = Transaction.objects.filter(
            user=user, status="completed", created_at__gte=since
        )
        metrics["transaction_count"] = transactions.count()
        metrics["transaction_volume"] = transactions.aggregate(total=django_models.Sum("amount"))[
            "total"
        ] or Decimal("0.00")

        # --- Marketplace activity ---
        if MARKETPLACE_AVAILABLE:
            metrics["opportunities_saved"] = SavedItem.objects.filter(
                user=user, saved_at__gte=since
            ).count()
            metrics["job_applications_submitted"] = JobApplication.objects.filter(
                applicant=user, applied_at__gte=since
            ).count()
            metrics["investments_initiated"] = (
                Investment.objects.filter(investor=user, commitment_date__gte=since).count()
                if hasattr(user, "investments_made")
                else 0
            )
        else:
            metrics["opportunities_saved"] = None
            metrics["job_applications_submitted"] = None
            metrics["investments_initiated"] = None

        return metrics

    @classmethod
    def get_platform_engagement_summary(cls, days: int = 30) -> Dict[str, Any]:
        """
        Platform-wide engagement summary for admin dashboards.

        Returns:
        - Daily Active Users (DAU)
        - Weekly Active Users (WAU)
        - Monthly Active Users (MAU)
        - New registrations
        - Retention indicators
        - Conversion funnel metrics
        """
        now = timezone.now()
        since_day = now - timedelta(days=1)
        since_week = now - timedelta(days=7)
        since_month = now - timedelta(days=30)

        summary: Dict[str, Any] = {}

        if AUDIT_AVAILABLE:
            dau = (
                LoginHistory.objects.filter(status="success", login_datetime__gte=since_day)
                .values("user")
                .distinct()
                .count()
            )
            wau = (
                LoginHistory.objects.filter(status="success", login_datetime__gte=since_week)
                .values("user")
                .distinct()
                .count()
            )
            mau = (
                LoginHistory.objects.filter(status="success", login_datetime__gte=since_month)
                .values("user")
                .distinct()
                .count()
            )
            summary["dau"] = dau
            summary["wau"] = wau
            summary["mau"] = mau
        else:
            summary["dau"] = summary["wau"] = summary["mau"] = None

        # New user registrations
        summary["new_users_today"] = User.objects.filter(date_joined__gte=since_day).count()
        summary["new_users_this_week"] = User.objects.filter(date_joined__gte=since_week).count()
        summary["new_users_this_month"] = User.objects.filter(date_joined__gte=since_month).count()
        summary["total_users"] = User.objects.filter(is_active=True).count()

        # Conversion funnel
        if MARKETPLACE_AVAILABLE:
            summary["funnel"] = {
                "registered": summary["total_users"],
                "made_investment": Investment.objects.filter(commitment_date__gte=since_month)
                .values("investor")
                .distinct()
                .count(),
                "applied_for_job": JobApplication.objects.filter(applied_at__gte=since_month)
                .values("applicant")
                .distinct()
                .count(),
                "saved_opportunity": SavedItem.objects.filter(saved_at__gte=since_month)
                .values("user")
                .distinct()
                .count(),
            }
        else:
            summary["funnel"] = {}

        return summary

    @classmethod
    def get_marketplace_analytics(cls, days: int = 30) -> Dict[str, Any]:
        """
        Marketplace-specific analytics for admin dashboards.

        Returns top-viewed opportunities, most-saved items, application stats,
        and business profile engagement metrics.
        """
        if not MARKETPLACE_AVAILABLE:
            return {}

        since = timezone.now() - timedelta(days=days)

        # Top opportunities by views
        top_opportunities = list(
            InvestmentOpportunity.objects.filter(status="open")
            .order_by("-views")
            .values("title", "views", "saves", "created_at")[:10]
        )

        # Top jobs by applications
        top_jobs = list(
            JobOpportunity.objects.filter(status="open")
            .order_by("-applications_count")
            .values("title", "applications_count", "views", "created_at")[:10]
        )

        # Application status breakdown
        app_status = dict(
            JobApplication.objects.filter(applied_at__gte=since)
            .values("status")
            .annotate(count=django_models.Count("id"))
            .values_list("status", "count")
        )

        # Business profile views
        top_businesses = list(
            BusinessProfile.objects.order_by("-profile_views").values(
                "company_name", "profile_views", "funding_stage"
            )[:10]
        )

        # Investment status breakdown
        investment_status = dict(
            Investment.objects.filter(commitment_date__gte=since)
            .values("status")
            .annotate(count=django_models.Count("id"))
            .values_list("status", "count")
        )

        return {
            "period_days": days,
            "top_opportunities_by_views": top_opportunities,
            "top_jobs_by_applications": top_jobs,
            "application_status_breakdown": app_status,
            "top_businesses_by_profile_views": top_businesses,
            "investment_status_breakdown": investment_status,
            "total_open_opportunities": InvestmentOpportunity.objects.filter(status="open").count(),
            "total_open_jobs": JobOpportunity.objects.filter(status="open").count(),
            "new_applications_this_period": JobApplication.objects.filter(
                applied_at__gte=since
            ).count(),
            "new_investments_this_period": Investment.objects.filter(
                commitment_date__gte=since
            ).count(),
        }
