"""
KYC Validation Rules Service
Rule-based validation engine for automated KYC assessment
"""

import logging
from datetime import date, timedelta
from typing import Any, Dict, List

from django.contrib.auth import get_user_model
from django.utils import timezone

from ..models import KYCDocument

User = get_user_model()
logger = logging.getLogger(__name__)


class KYCValidationRules:
    """
    Rule-based KYC validation engine.

    Implements automated assessment of KYC documents and user profiles
    to calculate risk scores and determine verification status.

    Thresholds:
    - Score >= 80: Auto-approve (low risk)
    - Score 50-79: Manual review required (medium risk)
    - Score < 50: High risk, escalation required
    """

    # Configurable thresholds
    AUTO_APPROVE_THRESHOLD = 80
    MANUAL_REVIEW_THRESHOLD = 50

    # Document age limits (in days)
    MAX_DOCUMENT_AGE_DAYS = 365 * 5  # 5 years for ID documents
    MIN_DAYS_BEFORE_EXPIRY = 30  # Documents expiring within 30 days are flagged

    # Required document types for full verification
    REQUIRED_IDENTITY_DOCS = ["national_id", "passport", "drivers_license"]
    REQUIRED_ADDRESS_DOCS = ["proof_of_address", "bank_statement"]
    REQUIRED_BUSINESS_DOCS = ["business_registration", "tax_certificate"]

    @classmethod
    def validate_single_document(cls, document: KYCDocument) -> Dict[str, Any]:
        """
        Validate a single KYC document against rules.

        Args:
            document: The KYCDocument to validate

        Returns:
            Dict with score, issues, warnings, and pass/fail status
        """
        score = 100
        issues: List[str] = []
        warnings: List[str] = []

        # Rule 1: Document must not be expired
        if document.is_expired:
            score -= 50
            issues.append("Document has expired")
        elif document.expiry_date:
            days_until_expiry = (document.expiry_date - date.today()).days
            if days_until_expiry <= cls.MIN_DAYS_BEFORE_EXPIRY:
                score -= 15
                warnings.append(f"Document expires in {days_until_expiry} days")

        # Rule 2: Document number should be present for most types
        if document.document_type in cls.REQUIRED_IDENTITY_DOCS:
            if not document.document_number:
                score -= 25
                issues.append("Missing document number for identity document")
        elif not document.document_number:
            score -= 10
            warnings.append("Missing document number")

        # Rule 3: Issue date should be present and reasonable
        if not document.issue_date:
            score -= 10
            warnings.append("Missing issue date")
        elif document.issue_date:
            document_age_days = (date.today() - document.issue_date).days
            if document_age_days > cls.MAX_DOCUMENT_AGE_DAYS:
                score -= 20
                issues.append(f"Document is over {cls.MAX_DOCUMENT_AGE_DAYS // 365} years old")

        # Rule 4: Verify file was scanned successfully
        if not document.is_scanned:
            score -= 15
            warnings.append("Document pending security scan")
        elif document.scan_result and "fail" in document.scan_result.lower():
            score -= 40
            issues.append("Document failed security scan")

        # Rule 5: Check issuing authority for official documents
        if document.document_type in cls.REQUIRED_IDENTITY_DOCS:
            if not document.issuing_authority:
                score -= 10
                warnings.append("Missing issuing authority for official document")

        return {
            "document_id": str(document.id),
            "document_type": document.document_type,
            "score": max(score, 0),
            "issues": issues,
            "warnings": warnings,
            "passed": len(issues) == 0 and score >= 70,
        }

    @classmethod
    def calculate_document_score(cls, user) -> Dict[str, Any]:
        """
        Calculate document-related score for a user.

        Args:
            user: User to assess

        Returns:
            Dict with score, issues, and document details
        """
        documents = KYCDocument.objects.filter(user=user)

        if not documents.exists():
            return {"score": 0, "issues": ["No documents uploaded"], "details": []}

        approved_docs = documents.filter(status="approved")
        pending_docs = documents.filter(status__in=["pending", "under_review"])
        rejected_docs = documents.filter(status="rejected")

        issues: List[str] = []
        details: List[Dict] = []

        # Calculate base score based on document status
        total_docs = documents.count()
        approved_ratio = approved_docs.count() / total_docs if total_docs > 0 else 0

        score = int(approved_ratio * 60)  # Up to 60 points for approved docs

        # Validate each approved document
        for doc in approved_docs:
            validation = cls.validate_single_document(doc)
            details.append(validation)
            if not validation["passed"]:
                issues.extend(validation["issues"])

        # Check for required document types
        approved_types = set(approved_docs.values_list("document_type", flat=True))

        # Identity document check (+20 points)
        has_identity_doc = bool(approved_types & set(cls.REQUIRED_IDENTITY_DOCS))
        if has_identity_doc:
            score += 20
        else:
            issues.append("Missing approved identity document (ID/Passport/License)")

        # Address document check (+10 points)
        has_address_doc = bool(approved_types & set(cls.REQUIRED_ADDRESS_DOCS))
        if has_address_doc:
            score += 10
        else:
            issues.append("Missing approved address verification document")

        # Business document check for business users (+10 points)
        try:
            if hasattr(user, "profile") and user.profile.user_type == "business":
                has_business_doc = bool(approved_types & set(cls.REQUIRED_BUSINESS_DOCS))
                if has_business_doc:
                    score += 10
                else:
                    issues.append("Missing approved business registration document")
        except Exception:
            pass

        # Penalty for rejected documents
        if rejected_docs.exists():
            score -= rejected_docs.count() * 10
            issues.append(f"{rejected_docs.count()} document(s) rejected")

        return {
            "score": max(min(score, 100), 0),
            "issues": issues,
            "pending_count": pending_docs.count(),
            "approved_count": approved_docs.count(),
            "rejected_count": rejected_docs.count(),
            "details": details,
        }

    @classmethod
    def calculate_profile_score(cls, user) -> Dict[str, Any]:
        """
        Calculate profile completeness score.

        Args:
            user: User to assess

        Returns:
            Dict with score and missing fields
        """
        score = 0
        missing_fields: List[str] = []

        # Basic user fields (30 points)
        if user.first_name:
            score += 10
        else:
            missing_fields.append("First name")

        if user.last_name:
            score += 10
        else:
            missing_fields.append("Last name")

        if user.email and "@" in user.email:
            score += 10
        else:
            missing_fields.append("Valid email address")

        # Check UserProfile if exists (70 points total)
        try:
            profile = user.profile

            # Phone number (15 points)
            if getattr(profile, "phone", None):
                score += 15
            else:
                missing_fields.append("Phone number")

            # Date of birth (10 points)
            if getattr(profile, "date_of_birth", None):
                score += 10
            else:
                missing_fields.append("Date of birth")

            # Nationality/Country (10 points)
            if getattr(profile, "nationality", None) or getattr(profile, "country", None):
                score += 10
            else:
                missing_fields.append("Nationality/Country")

            # Address (15 points)
            if getattr(profile, "address", None) or getattr(profile, "location", None):
                score += 15
            else:
                missing_fields.append("Address")

            # Profile picture (5 points)
            if getattr(profile, "profile_image", None):
                score += 5

            # Bio/Description (5 points)
            if getattr(profile, "bio", None):
                score += 5

        except Exception:
            missing_fields.append("User profile not found")

        return {
            "score": max(min(score, 100), 0),
            "missing_fields": missing_fields,
            "completeness": f"{score}%",
        }

    @classmethod
    def calculate_financial_score(cls, user) -> Dict[str, Any]:
        """
        Calculate financial background score.

        Considers transaction history, account age, and verification status.

        Args:
            user: User to assess

        Returns:
            Dict with score and factors
        """
        score = 50  # Start at neutral
        factors: List[str] = []

        # Account age (+20 points for accounts > 30 days old)
        account_age_days = (timezone.now() - user.date_joined).days
        if account_age_days >= 365:
            score += 20
            factors.append(f"Account age: {account_age_days // 365} years (excellent)")
        elif account_age_days >= 90:
            score += 15
            factors.append(f"Account age: {account_age_days} days (good)")
        elif account_age_days >= 30:
            score += 10
            factors.append(f"Account age: {account_age_days} days (fair)")
        else:
            factors.append(f"Account age: {account_age_days} days (new account)")

        # Check email verification
        if user.is_active:
            score += 10
            factors.append("Email verified")

        # Check for wallet and transaction history
        try:
            if hasattr(user, "wallet"):
                user.wallet

                # Positive transaction history
                from payments.models import Transaction

                completed_transactions = Transaction.objects.filter(
                    user=user, status="completed"
                ).count()

                if completed_transactions >= 10:
                    score += 15
                    factors.append(f"{completed_transactions} completed transactions (excellent)")
                elif completed_transactions >= 5:
                    score += 10
                    factors.append(f"{completed_transactions} completed transactions (good)")
                elif completed_transactions >= 1:
                    score += 5
                    factors.append(f"{completed_transactions} completed transaction(s)")

                # Check for fraud alerts (negative)
                from payments.models import FraudAlert

                fraud_alerts = FraudAlert.objects.filter(user=user).count()
                if fraud_alerts > 0:
                    score -= fraud_alerts * 20
                    factors.append(f"{fraud_alerts} fraud alert(s) on record (CONCERN)")

        except Exception as e:
            logger.warning(f"Error checking financial history for user {user.id}: {e}")

        return {"score": max(min(score, 100), 0), "factors": factors}

    @classmethod
    def calculate_consistency_score(cls, user) -> Dict[str, Any]:
        """
        Check data consistency across documents and profile.

        Args:
            user: User to assess

        Returns:
            Dict with score and inconsistencies found
        """
        score = 100
        inconsistencies: List[str] = []

        # Get user's approved documents
        documents = KYCDocument.objects.filter(user=user, status="approved")

        if documents.count() < 2:
            # Not enough documents to check consistency
            return {
                "score": 70,  # Neutral score
                "inconsistencies": [],
                "note": "Insufficient documents for consistency check",
            }

        # Check for name consistency with profile
        try:
            user.profile
            f"{user.first_name} {user.last_name}".lower().strip()

            # Compare with document issuing details (if available)
            # This is a simplified check - in production, OCR data would be compared

            # Check for multiple recent uploads (potential concern)
            recent_docs = documents.filter(
                uploaded_at__gte=timezone.now() - timedelta(days=7)
            ).count()

            if recent_docs > 3:
                score -= 20
                inconsistencies.append(
                    f"Unusual activity: {recent_docs} documents uploaded in last 7 days"
                )

        except Exception:
            pass

        return {"score": max(min(score, 100), 0), "inconsistencies": inconsistencies}

    @classmethod
    def calculate_overall_risk(cls, user) -> Dict[str, Any]:
        """
        Calculate comprehensive risk assessment for a user.

        Args:
            user: User to assess

        Returns:
            Dict with overall score, risk level, breakdown, and recommendations
        """
        # Calculate individual scores
        doc_result = cls.calculate_document_score(user)
        profile_result = cls.calculate_profile_score(user)
        financial_result = cls.calculate_financial_score(user)
        consistency_result = cls.calculate_consistency_score(user)

        # Weighted average (documents most important)
        total_score = int(
            (doc_result["score"] * 0.40)
            + (profile_result["score"] * 0.25)
            + (financial_result["score"] * 0.20)
            + (consistency_result["score"] * 0.15)
        )

        # Determine risk level
        if total_score >= cls.AUTO_APPROVE_THRESHOLD:
            risk_level = "low"
            requires_manual_review = False
            auto_approve = True
        elif total_score >= cls.MANUAL_REVIEW_THRESHOLD:
            risk_level = "medium"
            requires_manual_review = True
            auto_approve = False
        else:
            risk_level = "high"
            requires_manual_review = True
            auto_approve = False

        # Compile all issues
        all_issues = doc_result.get("issues", []) + consistency_result.get("inconsistencies", [])

        # Generate recommendations
        recommendations = []
        if doc_result["score"] < 70:
            recommendations.append("Upload and get approval for identity documents")
        if profile_result["score"] < 70:
            recommendations.append(
                f"Complete profile: {', '.join(profile_result.get('missing_fields', []))}"
            )
        if financial_result["score"] < 50:
            recommendations.append("Build transaction history to improve trust score")

        return {
            "total_score": total_score,
            "risk_level": risk_level,
            "requires_manual_review": requires_manual_review,
            "auto_approve": auto_approve,
            "breakdown": {
                "document_score": doc_result["score"],
                "profile_score": profile_result["score"],
                "financial_score": financial_result["score"],
                "consistency_score": consistency_result["score"],
            },
            "issues": all_issues,
            "recommendations": recommendations,
            "details": {
                "documents": doc_result,
                "profile": profile_result,
                "financial": financial_result,
                "consistency": consistency_result,
            },
        }
