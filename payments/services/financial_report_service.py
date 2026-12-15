import csv
from decimal import Decimal
from io import BytesIO, StringIO

from django.db.models import Count, Q, Sum
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from marketplace.models import EquityPosition, Investment
from payments.models import SegregatedFundsLedger, Transaction
from payments.services.valuation_engine import PortfolioAnalytics


class FinancialReportService:
    """
    Service to generate financial data structures for dashboards.
    Serves both Investors (Portfolio) and Businesses (Funding/Cap Table).
    """

    @staticmethod
    def get_investor_dashboard_data(user, start_date=None, end_date=None):
        """
        Get comprehensive financial data for an investor with optional date filtering.
        """
        # 1. Portfolio Summary
        investments = Investment.objects.filter(investor=user)

        # Apply date filters
        if start_date:
            investments = investments.filter(commitment_date__gte=start_date)
        if end_date:
            investments = investments.filter(commitment_date__lte=end_date)

        total_invested = investments.filter(
            status__in=["funds_deposited", "funds_allocated", "active", "completed"]
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

        active_investments = investments.filter(status="active").count()

        # 2. Asset Allocation (by Industry)
        allocation_by_industry = list(
            investments.values("opportunity__industry")
            .annotate(total_amount=Sum("amount"), count=Count("id"))
            .order_by("-total_amount")
        )

        # 3. Recent Activity (Transactions)
        transactions = Transaction.objects.filter(user=user)
        if start_date:
            transactions = transactions.filter(created_at__gte=start_date)
        if end_date:
            transactions = transactions.filter(created_at__lte=end_date)

        recent_activity = transactions.order_by("-created_at")[:5]

        # 4. Equity Positions (Current snapshot, not strictly date filterable but contextually relevant)
        equity_holdings = EquityPosition.objects.filter(
            holder_user=user, is_active=True
        ).select_related("business", "source_investment")

        # 5. Portfolio Valuation using Valuation Engine
        portfolio_valuation = PortfolioAnalytics.get_portfolio_summary(user)

        return {
            "total_invested": total_invested,
            "active_count": active_investments,
            "allocation_chart": allocation_by_industry,
            "recent_activity": recent_activity,
            "equity_holdings": equity_holdings,
            "investments_list": investments.order_by("-commitment_date")[:10],
            "date_range": {"start": start_date, "end": end_date},
            # Portfolio Valuation Data
            "portfolio_value": portfolio_valuation.get("total_current_value", Decimal("0")),
            "portfolio_gain_loss": portfolio_valuation.get("total_gain_loss", Decimal("0")),
            "portfolio_roi": portfolio_valuation.get("roi_percentage", Decimal("0")),
            "portfolio_investments": portfolio_valuation.get("investments", []),
            "valuation_date": portfolio_valuation.get("valuation_date"),
            "diversification_score": portfolio_valuation.get("diversification_score", 0),
            "top_performer": portfolio_valuation.get("top_performer"),
            "worst_performer": portfolio_valuation.get("worst_performer"),
        }

    @staticmethod
    def get_business_dashboard_data(user):
        """
        Funding received by a business: the total, its 80/10/10 split, who owns what, and investors.
        """
        funded = Investment.objects.filter(
            business=user, status__in=["funds_deposited", "funds_allocated", "active", "completed"]
        )
        total_raised = funded.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        cent = Decimal("0.01")
        tax_reserves = (total_raised * Decimal("0.10")).quantize(cent)
        platform_fees = (total_raised * Decimal("0.10")).quantize(cent)

        return {
            "total_raised": total_raised,
            "operational_funds_derived": total_raised - tax_reserves - platform_fees,
            "tax_reserves_derived": tax_reserves,
            "platform_fees_derived": platform_fees,
            "cap_table": EquityPosition.objects.filter(business=user, is_active=True)
            .select_related("holder_user")
            .order_by("-percentage"),
            "investors_list": funded.select_related("investor", "opportunity").order_by(
                "-commitment_date"
            ),
        }

    @staticmethod
    def get_investment_detail(investment_id, user):
        """
        Get detail data for a single investment, including ledger entries.
        Returns None if not found or user doesn't have access.
        """
        try:
            investment = Investment.objects.select_related(
                "investor", "business", "opportunity"
            ).get(id=investment_id)
        except Investment.DoesNotExist:
            return None

        # Only the investor or the business owner can view
        if investment.investor != user and investment.business != user and not user.is_staff:
            return None

        # Get ledger entries for this investment
        # AllocationService stores investment_id in metadata JSON field
        ledger_entries = SegregatedFundsLedger.objects.filter(
            Q(metadata__investment_id=investment.id)
            | Q(description__icontains=f": {investment.id} ")
        ).order_by("-created_at")

        return {
            "investment": investment,
            "ledger_entries": ledger_entries,
        }

    @staticmethod
    def get_staff_dashboard_data(user):
        """
        Get consolidated platform financial data for staff/directors.
        """
        from datetime import timedelta

        from django.contrib.auth.models import User as AuthUser

        from kyc.models import KYCDocument

        now = timezone.now()
        thirty_days_ago = now - timedelta(days=30)

        # Platform-wide transaction metrics
        total_volume = Transaction.objects.filter(status="completed").aggregate(
            total=Sum("amount")
        )["total"] or Decimal("0.00")

        volume_30d = Transaction.objects.filter(
            status="completed", created_at__gte=thirty_days_ago
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

        # Investment metrics
        total_investments = Investment.objects.filter(
            status__in=["active", "funds_allocated"]
        ).count()

        total_capital = Investment.objects.filter(
            status__in=["active", "funds_allocated"]
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")

        # User counts
        total_users = AuthUser.objects.filter(is_active=True).count()
        new_users_30d = AuthUser.objects.filter(date_joined__gte=thirty_days_ago).count()

        # Recent transactions
        recent_transactions = Transaction.objects.filter(status="completed").order_by(
            "-created_at"
        )[:10]

        # Platform revenue (BB 10% share)
        platform_revenue = total_capital * Decimal("0.10")

        # KYC Document data
        kyc_notifications = (
            KYCDocument.objects.filter(status__in=["approved", "rejected"])
            .select_related("user", "verified_by")
            .order_by("-verified_at")[:20]
        )

        kyc_documents = KYCDocument.objects.select_related("user", "verified_by").order_by(
            "-uploaded_at"
        )

        kyc_stats = {
            "total": KYCDocument.objects.count(),
            "approved": KYCDocument.objects.filter(status="approved").count(),
            "pending": KYCDocument.objects.filter(status__in=["pending", "under_review"]).count(),
            "rejected": KYCDocument.objects.filter(status="rejected").count(),
        }

        return {
            "total_volume": total_volume,
            "volume_30d": volume_30d,
            "total_investments": total_investments,
            "total_capital": total_capital,
            "platform_revenue": platform_revenue,
            "total_users": total_users,
            "new_users_30d": new_users_30d,
            "recent_transactions": recent_transactions,
            "kyc_notifications": kyc_notifications,
            "kyc_documents": kyc_documents,
            "kyc_stats": kyc_stats,
        }

    @staticmethod
    def export_investor_report_csv(user, start_date=None, end_date=None):
        """Export investor dashboard data to CSV with date range."""
        data = FinancialReportService.get_investor_dashboard_data(user, start_date, end_date)

        output = StringIO()
        writer = csv.writer(output)

        # Header
        writer.writerow(["Biashara Bridges - Investor Financial Report"])
        writer.writerow([f'Generated: {timezone.now().strftime("%Y-%m-%d %H:%M")}'])
        writer.writerow([f"Investor: {user.get_full_name() or user.username}"])

        if start_date or end_date:
            s_str = start_date.strftime("%Y-%m-%d") if start_date else "Start"
            e_str = end_date.strftime("%Y-%m-%d") if end_date else "Present"
            writer.writerow([f"Period: {s_str} to {e_str}"])

        writer.writerow([])

        # Summary
        writer.writerow(["Summary"])
        writer.writerow(
            ["Total Investments", data.get("investments_list", Investment.objects.none()).count()]
        )
        writer.writerow(["Active Investments", data["active_count"]])
        writer.writerow(["Total Committed", f"${data['total_invested']:,.2f}"])
        writer.writerow([])

        # Investments Detail
        writer.writerow(["Investment Details"])
        writer.writerow(["Business", "Amount", "Equity %", "Status", "Date"])

        for inv in data.get("investments_list", []):
            writer.writerow(
                [
                    inv.business.get_full_name() or inv.business.username,
                    f"${inv.amount:,.2f}",
                    f"{inv.equity_percentage}%",
                    inv.get_status_display(),
                    inv.commitment_date.strftime("%Y-%m-%d"),
                ]
            )

        return output.getvalue()

    @staticmethod
    def export_investor_report_pdf(user, start_date=None, end_date=None):
        """Export investor dashboard data to PDF with date range."""
        data = FinancialReportService.get_investor_dashboard_data(user, start_date, end_date)

        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter)
        elements = []
        styles = getSampleStyleSheet()

        # Title
        title = Paragraph("<b>Biashara Bridges - Investor Financial Report</b>", styles["Title"])
        elements.append(title)
        elements.append(Spacer(1, 12))

        # Metadata
        total_investments = data.get("investments_list", Investment.objects.none()).count()
        period_str = "All Time"
        if start_date or end_date:
            s_str = start_date.strftime("%Y-%m-%d") if start_date else "Start"
            e_str = end_date.strftime("%Y-%m-%d") if end_date else "Present"
            period_str = f"{s_str} to {e_str}"

        meta_text = f"""
        <b>Investor:</b> {user.get_full_name() or user.username}<br/>
        <b>Generated:</b> {timezone.now().strftime("%Y-%m-%d %H:%M")}<br/>
        <b>Period:</b> {period_str}<br/>
        <b>Total Investments:</b> {total_investments}<br/>
        <b>Total Committed:</b> ${data['total_invested']:,.2f}
        """
        elements.append(Paragraph(meta_text, styles["Normal"]))
        elements.append(Spacer(1, 20))

        # Investments Table
        table_data = [["Business", "Amount", "Equity %", "Status", "Date"]]

        for inv in data.get("investments_list", []):
            table_data.append(
                [
                    inv.business.username,
                    f"${inv.amount:,.2f}",
                    f"{inv.equity_percentage}%",
                    inv.get_status_display(),
                    inv.commitment_date.strftime("%Y-%m-%d"),
                ]
            )

        if len(table_data) > 1:
            table = Table(table_data)
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.grey),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, 0), 12),
                        ("BOTTOMPADDING", (0, 0), (-1, 0), 12),
                        ("BACKGROUND", (0, 1), (-1, -1), colors.beige),
                        ("GRID", (0, 0), (-1, -1), 1, colors.black),
                    ]
                )
            )

            elements.append(table)

        doc.build(elements)

        return buffer.getvalue()

    @staticmethod
    def export_staff_report_csv(user, start_date=None, end_date=None):
        """Export staff/director platform financial report to CSV."""
        output = StringIO()
        writer = csv.writer(output)

        writer.writerow(["Biashara Bridges - Platform Financial Report"])
        writer.writerow([f'Generated: {timezone.now().strftime("%Y-%m-%d %H:%M")}'])
        writer.writerow([f"Generated by: {user.get_full_name() or user.username}"])

        if start_date or end_date:
            s_str = start_date.strftime("%Y-%m-%d") if start_date else "Start"
            e_str = end_date.strftime("%Y-%m-%d") if end_date else "Present"
            writer.writerow([f"Period: {s_str} to {e_str}"])

        writer.writerow([])

        # Build queryset with date filtering
        txn_qs = Transaction.objects.filter(status="completed")
        inv_qs = Investment.objects.filter(status__in=["active", "funds_allocated"])
        if start_date:
            txn_qs = txn_qs.filter(created_at__gte=start_date)
            inv_qs = inv_qs.filter(commitment_date__gte=start_date)
        if end_date:
            txn_qs = txn_qs.filter(created_at__lte=end_date)
            inv_qs = inv_qs.filter(commitment_date__lte=end_date)

        total_volume = txn_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        total_capital = inv_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        platform_revenue = total_capital * Decimal("0.10")

        # Summary section
        writer.writerow(["Platform Summary"])
        writer.writerow(["Total Transaction Volume", f"${total_volume:,.2f}"])
        writer.writerow(["Total Capital Raised", f"${total_capital:,.2f}"])
        writer.writerow(["Platform Revenue (10%)", f"${platform_revenue:,.2f}"])
        writer.writerow(["Active Investments", inv_qs.count()])
        writer.writerow(["Total Transactions", txn_qs.count()])
        writer.writerow([])

        # Transaction detail
        writer.writerow(["Transaction Details"])
        writer.writerow(["Date", "User", "Type", "Gateway", "Amount", "Status"])
        for txn in txn_qs.order_by("-created_at")[:200]:
            writer.writerow(
                [
                    txn.created_at.strftime("%Y-%m-%d %H:%M"),
                    txn.user.username if txn.user else "N/A",
                    (
                        txn.get_transaction_type_display()
                        if hasattr(txn, "get_transaction_type_display")
                        else txn.transaction_type
                    ),
                    txn.gateway if hasattr(txn, "gateway") else "",
                    f"${txn.amount:,.2f}",
                    txn.status,
                ]
            )

        return output.getvalue()

    @staticmethod
    def export_staff_report_pdf(user, start_date=None, end_date=None):
        """Export staff/director platform financial report to PDF."""
        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter)
        elements = []
        styles = getSampleStyleSheet()

        # Title
        elements.append(
            Paragraph("<b>Biashara Bridges - Platform Financial Report</b>", styles["Title"])
        )
        elements.append(Spacer(1, 12))

        # Metadata
        period_str = "All Time"
        if start_date or end_date:
            s_str = start_date.strftime("%Y-%m-%d") if start_date else "Start"
            e_str = end_date.strftime("%Y-%m-%d") if end_date else "Present"
            period_str = f"{s_str} to {e_str}"

        # Build queryset with date filtering
        txn_qs = Transaction.objects.filter(status="completed")
        inv_qs = Investment.objects.filter(status__in=["active", "funds_allocated"])
        if start_date:
            txn_qs = txn_qs.filter(created_at__gte=start_date)
            inv_qs = inv_qs.filter(commitment_date__gte=start_date)
        if end_date:
            txn_qs = txn_qs.filter(created_at__lte=end_date)
            inv_qs = inv_qs.filter(commitment_date__lte=end_date)

        total_volume = txn_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        total_capital = inv_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        platform_revenue = total_capital * Decimal("0.10")

        meta_text = f"""
        <b>Generated by:</b> {user.get_full_name() or user.username}<br/>
        <b>Generated:</b> {timezone.now().strftime("%Y-%m-%d %H:%M")}<br/>
        <b>Period:</b> {period_str}<br/>
        <b>Total Volume:</b> ${total_volume:,.2f}<br/>
        <b>Capital Raised:</b> ${total_capital:,.2f}<br/>
        <b>Platform Revenue (10%):</b> ${platform_revenue:,.2f}<br/>
        <b>Active Investments:</b> {inv_qs.count()}<br/>
        <b>Total Transactions:</b> {txn_qs.count()}
        """
        elements.append(Paragraph(meta_text, styles["Normal"]))
        elements.append(Spacer(1, 20))

        # Transaction table
        elements.append(Paragraph("<b>Recent Transactions</b>", styles["Heading2"]))
        elements.append(Spacer(1, 8))

        table_data = [["Date", "User", "Type", "Amount", "Status"]]
        for txn in txn_qs.order_by("-created_at")[:50]:
            table_data.append(
                [
                    txn.created_at.strftime("%Y-%m-%d"),
                    txn.user.username if txn.user else "N/A",
                    (
                        txn.get_transaction_type_display()
                        if hasattr(txn, "get_transaction_type_display")
                        else str(txn.transaction_type)
                    ),
                    f"${txn.amount:,.2f}",
                    txn.status,
                ]
            )

        if len(table_data) > 1:
            table = Table(table_data)
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1a1a2e")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, 0), 10),
                        ("BOTTOMPADDING", (0, 0), (-1, 0), 10),
                        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f8f9fa")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                        (
                            "ROWBACKGROUNDS",
                            (0, 1),
                            (-1, -1),
                            [colors.white, colors.HexColor("#f0f0f0")],
                        ),
                    ]
                )
            )
            elements.append(table)
        else:
            elements.append(Paragraph("No transactions found for this period.", styles["Normal"]))

        doc.build(elements)
        return buffer.getvalue()
