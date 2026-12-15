from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from accounts.models import User, UserProfile
from audit.models import AuditLog
from compliance.models import SanctionCheckResult
from kyc.models import KYCDocument
from marketplace.models import Investment, InvestmentOpportunity, JobOpportunity
from payments.models import Transaction


class ExecutiveDashboardService:
    """
    Aggregate platform-wide metrics for directors/CEOs.
    """

    @staticmethod
    def get_platform_overview():
        """High-level platform health metrics."""
        now = timezone.now()
        thirty_days_ago = now - timedelta(days=30)

        # User metrics
        total_users = User.objects.filter(is_active=True).count()
        new_users_30d = User.objects.filter(date_joined__gte=thirty_days_ago).count()

        investors = UserProfile.objects.filter(category__slug="investor").count()

        businesses = UserProfile.objects.filter(category__slug="business").count()

        # Transaction metrics
        total_volume = Transaction.objects.filter(status="completed").aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0")

        volume_30d = Transaction.objects.filter(
            status="completed", created_at__gte=thirty_days_ago
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

        # Investment metrics
        total_investments = Investment.objects.filter(
            status__in=["active", "funds_allocated"]
        ).count()

        total_capital_raised = Investment.objects.filter(
            status__in=["active", "funds_allocated"]
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

        # 80/10/10 Allocation Breakdown
        to_businesses = total_capital_raised * Decimal("0.80")
        platform_revenue = total_capital_raised * Decimal("0.10")
        to_taxes = total_capital_raised * Decimal("0.10")

        # BB's 10% sub-breakdown
        finders_fee = total_capital_raised * Decimal("0.02")
        capacity_building = total_capital_raised * Decimal("0.03")
        board_oversight = total_capital_raised * Decimal("0.02")
        equity_cushion = total_capital_raised * Decimal("0.03")

        return {
            "total_users": total_users,
            "new_users_30d": new_users_30d,
            "investors": investors,
            "businesses": businesses,
            "total_volume": total_volume,
            "volume_30d": volume_30d,
            "total_investments": total_investments,
            "to_businesses": to_businesses,
            "to_taxes": to_taxes,
            "finders_fee": finders_fee,
            "capacity_building": capacity_building,
            "board_oversight": board_oversight,
            "equity_cushion": equity_cushion,
            "total_capital_raised": total_capital_raised,
            "platform_revenue": platform_revenue,
        }

    @staticmethod
    def get_compliance_status():
        """Compliance and risk overview."""
        # KYC status
        kyc_pending = KYCDocument.objects.filter(status="pending").count()

        kyc_approved = KYCDocument.objects.filter(status="approved").count()

        kyc_rejected = KYCDocument.objects.filter(status="rejected").count()

        # OFAC checks
        sanction_matches = SanctionCheckResult.objects.filter(
            status__in=["potential_match", "confirmed_match"]
        ).count()

        pending_review = SanctionCheckResult.objects.filter(
            status__in=["potential_match", "confirmed_match"], reviewed_by__isnull=True
        ).count()

        return {
            "kyc_pending": kyc_pending,
            "kyc_approved": kyc_approved,
            "kyc_rejected": kyc_rejected,
            "sanction_matches": sanction_matches,
            "pending_review": pending_review,
        }

    @staticmethod
    def get_activity_metrics():
        """Platform activity and engagement."""
        now = timezone.now()
        seven_days_ago = now - timedelta(days=7)

        # Active opportunities
        open_opportunities = InvestmentOpportunity.objects.filter(status="open").count()

        open_jobs = JobOpportunity.objects.filter(status="open").count()

        # Recent activity
        recent_logins = (
            AuditLog.objects.filter(event_type="login_success", created_at__gte=seven_days_ago)
            .values("user")
            .distinct()
            .count()
        )

        recent_transactions = Transaction.objects.filter(
            created_at__gte=seven_days_ago, status="completed"
        ).count()

        return {
            "open_opportunities": open_opportunities,
            "open_jobs": open_jobs,
            "recent_logins_7d": recent_logins,
            "recent_transactions_7d": recent_transactions,
        }

    @staticmethod
    def get_growth_trends():
        """6-month growth trends for charts."""
        trends = []

        for i in range(6):
            month_start = timezone.now().replace(day=1) - timedelta(days=30 * i)
            month_end = month_start + timedelta(days=30)

            users_count = User.objects.filter(
                date_joined__gte=month_start, date_joined__lt=month_end
            ).count()

            investments_count = Investment.objects.filter(
                commitment_date__gte=month_start, commitment_date__lt=month_end
            ).count()

            volume = Transaction.objects.filter(
                created_at__gte=month_start, created_at__lt=month_end, status="completed"
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

            trends.insert(
                0,
                {
                    "month": month_start.strftime("%b %Y"),
                    "users": users_count,
                    "investments": investments_count,
                    "volume": float(volume),
                },
            )

        return trends
