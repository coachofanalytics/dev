"""
Data Export Service for GDPR Article 15 compliance.

Provides user data export in multiple formats:
- JSON: Machine-readable format
- CSV: Spreadsheet format
- PDF: Human-readable format
"""

import csv
import io
import json
import logging
from datetime import datetime
from typing import Any, Dict, Optional

from django.contrib.auth.models import User
from django.utils import timezone

from gdpr.models import DataExportRequest

logger = logging.getLogger(__name__)


class DataExportService:
    """
    Service for exporting user data in GDPR-compliant format.

    GDPR Article 15: Right of access by the data subject
    GDPR Article 20: Right to data portability
    """

    @staticmethod
    def create_export_request(user: User, export_format: str = "json") -> DataExportRequest:
        """
        Create a new data export request.

        Args:
            user: User requesting export
            export_format: Format for export (json, csv, pdf)

        Returns:
            DataExportRequest: Created request

        Raises:
            ValueError: If invalid format specified
        """
        valid_formats = ["json", "csv", "pdf"]
        if export_format not in valid_formats:
            raise ValueError(f"Invalid format. Must be one of: {', '.join(valid_formats)}")

        # Check for existing pending requests
        existing = DataExportRequest.objects.filter(
            user=user, status__in=["pending", "processing"]
        ).first()

        if existing:
            logger.info(f"Returning existing export request {existing.id} for user {user.username}")
            return existing

        # Create new request
        request = DataExportRequest.objects.create(
            user=user,
            export_format=export_format,
            status="pending",
        )

        logger.info(f"Created data export request {request.id} for user {user.username}")
        return request

    @classmethod
    def collect_user_data(cls, user: User) -> Dict[str, Any]:
        """
        Collect all user data from across the system.

        Args:
            user: User to collect data for

        Returns:
            Dictionary containing all user data
        """
        data = {
            "export_info": {
                "exported_at": timezone.now().isoformat(),
                "export_format": "complete",
                "gdpr_article": "Article 15 - Right of access",
            },
            "personal_info": cls._get_personal_info(user),
            "profile": cls._get_profile_data(user),
            "authentication": cls._get_authentication_data(user),
            "marketplace": cls._get_marketplace_data(user),
            "payments": cls._get_payment_data(user),
            "audit_logs": cls._get_audit_logs(user),
            "consent_records": cls._get_consent_records(user),
            "identity_documents": cls._get_identity_documents(user),
            "messages_sent": cls._get_messages(user),
        }

        logger.info(f"Collected data for user {user.username}")
        return data

    @staticmethod
    def _get_identity_documents(user: User) -> list:
        from kyc.models import KYCDocument

        return [
            {
                "type": d.get_document_type_display(),
                "number": d.document_number,
                "status": d.status,
                "uploaded_at": d.uploaded_at.isoformat(),
            }
            for d in KYCDocument.objects.filter(user=user)
        ]

    @staticmethod
    def _get_messages(user: User) -> list:
        from messaging.models import Message

        return [
            {"sent_at": m.sent_at.isoformat(), "text": m.body}
            for m in Message.objects.filter(sender=user).order_by("sent_at")
        ]

    @staticmethod
    def _get_personal_info(user: User) -> Dict[str, Any]:
        """Get basic personal information."""
        return {
            "username": user.username,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "date_joined": user.date_joined.isoformat(),
            "last_login": user.last_login.isoformat() if user.last_login else None,
            "is_active": user.is_active,
        }

    @staticmethod
    def _get_profile_data(user: User) -> Optional[Dict[str, Any]]:
        """Get user profile data."""
        from accounts.models import UserProfile

        profile = UserProfile.objects.filter(user=user).select_related("category").first()
        if not profile:
            return None

        fields = [
            "bio",
            "company_name",
            "job_title",
            "country",
            "phone",
            "alternate_email",
            "location",
            "address",
            "website",
            "linkedin_url",
            "twitter_handle",
            "facebook_url",
            "years_of_experience",
            "industry",
            "skills",
        ]
        return {
            "account_type": profile.category.name if profile.category else None,
            **{field: getattr(profile, field) for field in fields},
            "date_of_birth": profile.date_of_birth.isoformat() if profile.date_of_birth else None,
            "profile_image": profile.profile_image.name if profile.profile_image else None,
            "document": profile.document.name if profile.document else None,
            "created_at": profile.created_at.isoformat(),
            "updated_at": profile.updated_at.isoformat(),
        }

    @staticmethod
    def _get_authentication_data(user: User) -> Dict[str, Any]:
        """Get authentication-related data."""
        try:
            from accounts.mfa.models import MFADevice
            from audit.models import LoginHistory

            mfa_device = MFADevice.objects.filter(user=user).first()

            # Get recent login history (last 100)
            login_history = LoginHistory.objects.filter(user=user).order_by("-attempted_at")[:100]

            return {
                "mfa_enabled": mfa_device.is_active if mfa_device else False,
                "mfa_device_name": mfa_device.device_name if mfa_device else None,
                "mfa_activated_at": (
                    mfa_device.activated_at.isoformat()
                    if mfa_device and mfa_device.activated_at
                    else None
                ),
                "recent_logins": [
                    {
                        "timestamp": login.attempted_at.isoformat(),
                        "status": login.status,
                        "ip_address": login.ip_address,
                        "location": login.location,
                        "device_type": login.device_type,
                        "browser": login.browser,
                    }
                    for login in login_history
                ],
            }
        except Exception as e:
            logger.error(f"Error collecting authentication data: {e}")
            return {}

    @staticmethod
    def _get_marketplace_data(user: User) -> Dict[str, Any]:
        """Get marketplace-related data."""
        from marketplace.models import (
            BusinessProfile,
            Investment,
            InvestmentOpportunity,
            JobApplication,
            JobOpportunity,
        )

        return {
            "businesses": [
                {
                    "company_name": b.company_name,
                    "industry": b.industry,
                    "company_size": b.company_size,
                    "funding_stage": b.funding_stage,
                    "created_at": b.created_at.isoformat(),
                }
                for b in BusinessProfile.objects.filter(user=user)
            ],
            "investment_opportunities": [
                {
                    "title": o.title,
                    "description": o.description,
                    "amount_seeking": str(o.amount_seeking),
                    "status": o.status,
                    "created_at": o.created_at.isoformat(),
                }
                for o in InvestmentOpportunity.objects.filter(business=user)
            ],
            "job_opportunities": [
                {
                    "title": j.title,
                    "description": j.description,
                    "location": j.location,
                    "status": j.status,
                    "created_at": j.created_at.isoformat(),
                }
                for j in JobOpportunity.objects.filter(business=user)
            ],
            "investments": [
                {
                    "opportunity": i.opportunity.title,
                    "amount": str(i.amount),
                    "equity_percentage": str(i.equity_percentage),
                    "status": i.status,
                    "date": i.commitment_date.isoformat(),
                }
                for i in Investment.objects.filter(investor=user).select_related("opportunity")
            ],
            "job_applications": [
                {
                    "job": a.job.title,
                    "cover_letter": a.cover_letter,
                    "status": a.status,
                    "date": a.applied_at.isoformat(),
                }
                for a in JobApplication.objects.filter(applicant=user).select_related("job")
            ],
        }

    @staticmethod
    def _get_payment_data(user: User) -> Dict[str, Any]:
        """Get payment-related data."""
        from payments.models import Transaction, UserSubscription, Wallet

        wallet = Wallet.objects.filter(user=user).first()
        return {
            "wallet": (
                {
                    "balance": str(wallet.balance),
                    "currency": wallet.currency,
                    "created_at": wallet.created_at.isoformat(),
                }
                if wallet
                else None
            ),
            "transactions": [
                {
                    "id": t.transaction_id,
                    "type": t.transaction_type,
                    "amount": str(t.amount),
                    "currency": t.currency,
                    "status": t.status,
                    "description": t.summary,
                    "created_at": t.created_at.isoformat(),
                }
                for t in Transaction.objects.filter(user=user).order_by("-created_at")
            ],
            "subscriptions": [
                {
                    "plan": s.plan.name,
                    "status": s.status,
                    "start_date": s.start_date.isoformat() if s.start_date else None,
                    "end_date": s.end_date.isoformat() if s.end_date else None,
                }
                for s in UserSubscription.objects.filter(user=user).select_related("plan")
            ],
        }

    @staticmethod
    def _get_audit_logs(user: User) -> list:
        """Get audit log entries (last 500)."""
        try:
            from audit.models import AuditLog

            logs = AuditLog.objects.filter(user=user).order_by("-created_at")[:500]

            return [
                {
                    "event_type": log.event_type,
                    "description": log.description,
                    "ip_address": log.ip_address,
                    "created_at": log.created_at.isoformat(),
                }
                for log in logs
            ]
        except Exception as e:
            logger.error(f"Error collecting audit logs: {e}")
            return []

    @staticmethod
    def _get_consent_records(user: User) -> list:
        """Get consent records."""
        try:
            from gdpr.models import ConsentRecord

            consents = ConsentRecord.objects.filter(user=user)

            return [
                {
                    "consent_type": consent.consent_type,
                    "is_given": consent.is_given,
                    "version": consent.version,
                    "given_at": consent.given_at.isoformat() if consent.given_at else None,
                    "withdrawn_at": (
                        consent.withdrawn_at.isoformat() if consent.withdrawn_at else None
                    ),
                }
                for consent in consents
            ]
        except Exception as e:
            logger.error(f"Error collecting consent records: {e}")
            return []

    @classmethod
    def export_to_json(cls, user: User) -> str:
        """
        Export user data to JSON format.

        Args:
            user: User to export data for

        Returns:
            JSON string of user data
        """
        data = cls.collect_user_data(user)
        return json.dumps(data, indent=2, ensure_ascii=False)

    @classmethod
    def export_to_csv(cls, user: User) -> str:
        """
        Export user data to CSV format.

        Args:
            user: User to export data for

        Returns:
            CSV string of user data
        """
        data = cls.collect_user_data(user)

        output = io.StringIO()
        writer = csv.writer(output)

        # Write header
        writer.writerow(["Category", "Field", "Value"])

        # Flatten and write data
        def write_dict(prefix: str, d: dict):
            for key, value in d.items():
                if isinstance(value, dict):
                    write_dict(f"{prefix}.{key}", value)
                elif isinstance(value, list):
                    writer.writerow([prefix, key, f"{len(value)} items"])
                else:
                    writer.writerow([prefix, key, str(value)])

        write_dict("user_data", data)

        return output.getvalue()

    @classmethod
    def process_export_request(cls, request_id: str) -> bool:
        """
        Process a data export request.

        Args:
            request_id: UUID of export request

        Returns:
            True if successful, False otherwise
        """
        try:
            request = DataExportRequest.objects.get(id=request_id)
            request.mark_processing()

            user = request.user
            export_format = request.export_format

            # Generate export
            if export_format == "json":
                data = cls.export_to_json(user)
            elif export_format == "csv":
                data = cls.export_to_csv(user)
            elif export_format == "pdf":
                # PDF export would require additional library (ReportLab or WeasyPrint)
                # For now, export as JSON
                logger.warning("PDF export not yet implemented, using JSON")
                data = cls.export_to_json(user)
            else:
                raise ValueError(f"Unsupported format: {export_format}")

            # Save to file (in production, use cloud storage)
            file_name = f"user_data_{user.username}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{export_format}"
            file_path = f"/exports/{file_name}"  # This should be a real file path in production

            # In production, save to file system or cloud storage
            # For now, we'll just store the path
            file_size = len(data.encode("utf-8"))

            request.mark_completed(file_path=file_path, file_size=file_size)

            logger.info(f"Successfully processed export request {request_id}")
            return True

        except DataExportRequest.DoesNotExist:
            logger.error(f"Export request {request_id} not found")
            return False
        except Exception as e:
            logger.error(f"Error processing export request {request_id}: {e}")
            try:
                request.mark_failed(str(e))
            except Exception:
                pass
            return False
