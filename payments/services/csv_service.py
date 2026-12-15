import csv
import io

from django.utils import timezone


class CSVReportService:
    """
    Service to generate CSV reports for financial data.
    """

    @staticmethod
    def generate_investor_report(data):
        """
        Generate CSV for Investor Dashboard Data.
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer)

        # Header
        writer.writerow(["Investor Portfolio Report", f"Generated: {timezone.now()}"])
        writer.writerow([])

        # Summary
        writer.writerow(["Summary Metrics"])
        writer.writerow(["Total Invested", data.get("total_invested")])
        writer.writerow(["Active Investments", data.get("active_count")])
        writer.writerow([])

        # Portfolio
        writer.writerow(["Investment Portfolio"])
        writer.writerow(["Business", "Opportunity", "Date", "Amount", "Equity %", "Status"])

        for inv in data.get("investments_list", []):
            writer.writerow(
                [
                    inv.business.username,
                    inv.opportunity.title,
                    inv.commitment_date,
                    inv.amount,
                    inv.equity_percentage,
                    inv.status,
                ]
            )

        return buffer.getvalue()

    @staticmethod
    def generate_business_report(data):
        """
        Generate CSV for Business Financial Dashboard.
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer)

        writer.writerow(["Business Financial Report", f"Generated: {timezone.now()}"])
        writer.writerow([])

        writer.writerow(["Funding Overview"])
        writer.writerow(["Total Raised", data.get("total_raised")])
        writer.writerow(["Operational Funds (80%)", data.get("operational_funds_derived")])
        writer.writerow(["Tax Reserves (10%)", data.get("tax_reserves_derived")])
        writer.writerow(["Platform Fees (10%)", data.get("platform_fees_derived")])
        writer.writerow([])

        writer.writerow(["Cap Table"])
        writer.writerow(["Holder", "Type", "Percentage"])
        for pos in data.get("cap_table", []):
            writer.writerow(
                [
                    pos.holder_name or pos.holder_user.username,
                    pos.get_holder_type_display(),
                    pos.percentage,
                ]
            )

        return buffer.getvalue()

    @staticmethod
    def generate_staff_report(data):
        """
        Generate CSV for Staff/Director Dashboard.
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer)

        writer.writerow(["Director Financial Report", f"Generated: {timezone.now()}"])
        writer.writerow([])

        writer.writerow(["Platform Metrics"])
        writer.writerow(["Total Platform Fees", data.get("platform_fees_total")])
        writer.writerow(["Total Volume", data.get("total_volume")])
        writer.writerow(["Total Capital Raised", data.get("total_raised_all")])
        writer.writerow([])

        writer.writerow(["Recent Fee Collections"])
        writer.writerow(["ID", "Date", "Description", "Amount"])
        for fee in data.get("recent_fees", []):
            writer.writerow([fee.entry_id, fee.created_at, fee.description, fee.amount])

        return buffer.getvalue()
