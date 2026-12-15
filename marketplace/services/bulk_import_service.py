import csv
import io
import logging
from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Tuple

from django.contrib.auth import get_user_model

from marketplace.models import InvestmentOpportunity

User = get_user_model()
logger = logging.getLogger(__name__)


class BulkImportService:
    """
    Service for bulk importing investment opportunities from CSV.
    """

    REQUIRED_FIELDS = [
        "title",
        "description",
        "amount_seeking",
        "minimum_investment",
        "equity_percentage",
        "industry",
        "stage",
    ]

    @classmethod
    def process_csv(cls, file, user: User) -> Tuple[int, int, List[str]]:
        """
        Process a CSV file and create InvestmentOpportunity records.

        Args:
            file: The uploaded CSV file object
            user: The user (business) creating the opportunities

        Returns:
            Tuple of (success_count, error_count, error_messages)
        """
        success_count = 0
        error_count = 0
        errors = []

        try:
            # Decode file
            decoded_file = file.read().decode("utf-8-sig")  # handle potential BOM
            io_string = io.StringIO(decoded_file)
            reader = csv.DictReader(io_string)

            # Validate headers
            if not reader.fieldnames:
                return 0, 1, ["Empty CSV file"]

            missing_fields = [
                field for field in cls.REQUIRED_FIELDS if field not in reader.fieldnames
            ]
            if missing_fields:
                return 0, 1, [f"Missing required columns: {', '.join(missing_fields)}"]

            for index, row in enumerate(reader, start=1):
                try:
                    cls._create_opportunity(row, user)
                    success_count += 1
                except Exception as e:
                    error_count += 1
                    errors.append(f"Row {index}: {str(e)}")

        except Exception as e:
            return 0, 1, [f"File processing error: {str(e)}"]

        return success_count, error_count, errors

    @classmethod
    def _create_opportunity(cls, row: Dict[str, str], user: User):
        """Create a singles opportunity from a CSV row."""

        # Clean and validate data
        title = row.get("title", "").strip()
        if not title:
            raise ValueError("Title is required")

        # Parse decimals
        try:
            amount = Decimal(row.get("amount_seeking", "0").replace(",", ""))
            min_inv = Decimal(row.get("minimum_investment", "0").replace(",", ""))
            equity = Decimal(row.get("equity_percentage", "0").replace("%", ""))
        except Exception:
            raise ValueError("Invalid number format for amount or equity")

        # Industry validation (basic)
        industry = row.get("industry", "Other").strip()
        # Optional: Check if industry is in choices, else default to Other?
        # valid_industries = [c[0] for c in INDUSTRY_CHOICES]
        # if industry not in valid_industries: ...

        # Date parsing
        deadline = None
        deadline_str = row.get("deadline", "").strip()
        if deadline_str:
            try:
                # Try common formats
                for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
                    try:
                        deadline = datetime.strptime(deadline_str, fmt).date()
                        break
                    except Exception:
                        pass
            except Exception:
                pass  # Ignore invalid date

        InvestmentOpportunity.objects.create(
            business=user,
            title=title,
            description=row.get("description", ""),
            amount_seeking=amount,
            minimum_investment=min_inv,
            equity_percentage=equity,
            industry=industry,
            stage=row.get("stage", "seed").lower(),
            investment_type=row.get("investment_type", "equity").lower(),
            deadline=deadline,
            status="open",
        )
