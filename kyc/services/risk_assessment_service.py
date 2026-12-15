"""
KYC Risk Assessment Service
Orchestrates automated KYC assessment and manages risk score records
"""

import logging
from typing import Any, Dict, Optional, Tuple

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from audit.services import AuditService

from ..models import KYCDocument, KYCEscalation, KYCRiskScore
from .validation_rules import KYCValidationRules

User = get_user_model()
logger = logging.getLogger(__name__)


class RiskAssessmentService:
    """
    Service for managing automated KYC risk assessments.

    Provides methods to:
    - Trigger assessments on document upload
    - Calculate and store risk scores
    - Escalate high-risk cases
    - Provide assessment history
    """

    @classmethod
    @transaction.atomic
    def assess_user(cls, user, triggered_by: str = "manual") -> KYCRiskScore:
        """
        Perform a complete risk assessment for a user.

        Args:
            user: User to assess
            triggered_by: What triggered the assessment (e.g., 'document_upload', 'manual', 'scheduled')

        Returns:
            KYCRiskScore object with the assessment results
        """
        logger.info(
            f"Starting KYC risk assessment for user {user.id} (triggered by: {triggered_by})"
        )

        # Calculate risk using validation rules
        risk_data = KYCValidationRules.calculate_overall_risk(user)

        # Get or create risk score record
        risk_score, created = KYCRiskScore.objects.get_or_create(user=user)

        # Update with new assessment data
        risk_score.total_score = risk_data["total_score"]
        risk_score.risk_level = risk_data["risk_level"]
        risk_score.requires_manual_review = risk_data["requires_manual_review"]

        # Store component scores
        breakdown = risk_data["breakdown"]
        risk_score.document_score = breakdown["document_score"]
        risk_score.profile_score = breakdown["profile_score"]
        risk_score.financial_score = breakdown["financial_score"]
        risk_score.consistency_score = breakdown["consistency_score"]

        # Store issues and recommendations
        risk_score.issues_found = risk_data["issues"]
        risk_score.recommendations = risk_data["recommendations"]

        # Determine assessment status
        if risk_data["auto_approve"]:
            risk_score.assessment_status = "auto_approved"
            risk_score.auto_approved = True
            risk_score.requires_manual_review = False
            logger.info(f"User {user.id} auto-approved with score {risk_data['total_score']}")
        elif risk_data["risk_level"] == "high":
            risk_score.assessment_status = "escalated"
            cls._create_escalation(user, risk_score, risk_data)
            logger.warning(f"User {user.id} escalated - high risk score {risk_data['total_score']}")
        else:
            risk_score.assessment_status = "manual_review"
            logger.info(f"User {user.id} requires manual review - score {risk_data['total_score']}")

        risk_score.save()

        # Log the assessment
        try:
            AuditService.log_event(
                event_type="kyc_assessment",
                user=user,
                description=f"KYC risk assessment completed: {risk_data['risk_level']} risk ({risk_data['total_score']}/100)",
                metadata={
                    "risk_score_id": str(risk_score.id),
                    "triggered_by": triggered_by,
                    "score": risk_data["total_score"],
                    "risk_level": risk_data["risk_level"],
                    "auto_approved": risk_data["auto_approve"],
                },
            )
        except Exception as e:
            logger.warning(f"Failed to log KYC assessment to audit: {e}")

        return risk_score

    @classmethod
    def _create_escalation(cls, user, risk_score: KYCRiskScore, risk_data: Dict) -> KYCEscalation:
        """
        Create an escalation ticket for high-risk cases.

        Args:
            user: User being escalated
            risk_score: The risk score record
            risk_data: Assessment data

        Returns:
            Created KYCEscalation object
        """
        # Determine primary reason for escalation
        issues = risk_data.get("issues", [])

        if any("expired" in issue.lower() for issue in issues):
            reason = "expired_documents"
        elif any("rejected" in issue.lower() for issue in issues):
            reason = "incomplete_documents"
        elif any("fraud" in issue.lower() for issue in issues):
            reason = "suspicious_activity"
        elif any(
            "inconsistent" in issue.lower() or "mismatch" in issue.lower() for issue in issues
        ):
            reason = "document_mismatch"
        else:
            reason = "high_risk_score"

        # Determine priority
        if risk_data["total_score"] < 30:
            priority = "urgent"
        elif risk_data["total_score"] < 40:
            priority = "high"
        else:
            priority = "medium"

        # Create escalation
        escalation = KYCEscalation.objects.create(
            user=user,
            risk_score=risk_score,
            priority=priority,
            reason=reason,
            description=f"Automated escalation: Risk score {risk_data['total_score']}/100\n\n"
            f"Issues identified:\n"
            + "\n".join(f"- {issue}" for issue in issues)
            + "\n\nRecommendations:\n"
            + "\n".join(f"- {rec}" for rec in risk_data.get("recommendations", [])),
        )

        logger.info(
            f"Created escalation {escalation.id} for user {user.id} with priority {priority}"
        )

        return escalation

    @classmethod
    def on_document_change(cls, document: KYCDocument) -> Optional[KYCRiskScore]:
        """
        Trigger reassessment when a document status changes.

        Called via signals when documents are approved/rejected.

        Args:
            document: The document that changed

        Returns:
            Updated KYCRiskScore or None if assessment skipped
        """
        if document.status in ["approved", "rejected"]:
            return cls.assess_user(document.user, triggered_by="document_update")
        return None

    @classmethod
    def get_user_assessment(cls, user) -> Optional[Dict[str, Any]]:
        """
        Get the current assessment status for a user.

        Args:
            user: User to check

        Returns:
            Dict with assessment details or None if not assessed
        """
        try:
            risk_score = KYCRiskScore.objects.get(user=user)

            # Clean recommendations - filter out invalid entries (template syntax, etc.)
            recommendations = risk_score.recommendations or []
            if isinstance(recommendations, list):
                cleaned_recommendations = [
                    rec
                    for rec in recommendations
                    if rec and isinstance(rec, str) and "{{" not in rec and "}}" not in rec
                ]
                # If we filtered out bad data, update the database
                if len(cleaned_recommendations) != len(recommendations):
                    logger.warning(
                        f"Cleaned {len(recommendations) - len(cleaned_recommendations)} invalid recommendations for user {user.id}"
                    )
                    # Recalculate fresh recommendations if all were invalid
                    if not cleaned_recommendations:
                        risk_data = KYCValidationRules.calculate_overall_risk(user)
                        cleaned_recommendations = risk_data.get("recommendations", [])
                        risk_score.recommendations = cleaned_recommendations
                        risk_score.save(update_fields=["recommendations"])
            else:
                cleaned_recommendations = []

            return {
                "score": risk_score.total_score,
                "risk_level": risk_score.risk_level,
                "status": risk_score.assessment_status,
                "is_approved": risk_score.is_approved,
                "requires_review": risk_score.requires_manual_review,
                "breakdown": {
                    "documents": risk_score.document_score,
                    "profile": risk_score.profile_score,
                    "financial": risk_score.financial_score,
                    "consistency": risk_score.consistency_score,
                },
                "issues": risk_score.issues_found,
                "recommendations": cleaned_recommendations,
                "assessed_at": risk_score.assessed_at,
            }
        except KYCRiskScore.DoesNotExist:
            return None

    @classmethod
    def get_pending_reviews(cls, limit: int = 50) -> list:
        """
        Get list of users requiring manual review.

        Args:
            limit: Maximum number of records to return

        Returns:
            List of KYCRiskScore objects needing review
        """
        return list(
            KYCRiskScore.objects.filter(requires_manual_review=True, manually_reviewed=False)
            .select_related("user")
            .order_by("-assessed_at")[:limit]
        )

    @classmethod
    def get_open_escalations(cls, assigned_to=None, limit: int = 50) -> list:
        """
        Get list of open escalation tickets.

        Args:
            assigned_to: Filter by assigned staff (optional)
            limit: Maximum number of records

        Returns:
            List of KYCEscalation objects
        """
        queryset = KYCEscalation.objects.filter(
            status__in=["open", "in_progress", "pending_info"]
        ).select_related("user", "risk_score", "assigned_to")

        if assigned_to:
            queryset = queryset.filter(assigned_to=assigned_to)

        return list(queryset.order_by("-priority", "-created_at")[:limit])

    @classmethod
    @transaction.atomic
    def complete_manual_review(
        cls, risk_score: KYCRiskScore, staff_user, approved: bool, notes: str = ""
    ) -> Tuple[bool, str]:
        """
        Complete manual review of a risk assessment.

        Args:
            risk_score: The risk score to review
            staff_user: Staff member performing review
            approved: Whether to approve the user
            notes: Review notes

        Returns:
            Tuple of (success, message)
        """
        try:
            risk_score.complete_manual_review(staff_user, approved, notes)

            # If approved, potentially update their KYC verification level
            if approved:
                from ..models import KYCVerificationLevel

                level, _ = KYCVerificationLevel.objects.get_or_create(user=risk_score.user)
                level.update_level()

            # Close any related escalations
            KYCEscalation.objects.filter(
                risk_score=risk_score, status__in=["open", "in_progress", "pending_info"]
            ).update(
                status="resolved",
                resolved_by=staff_user,
                resolved_at=timezone.now(),
                resolution_notes=f"Resolved via manual review. Approved: {approved}",
            )

            # Log the review
            try:
                AuditService.log_event(
                    event_type="kyc_manual_review",
                    user=staff_user,
                    description=f"Manual KYC review completed for {risk_score.user.username}. Approved: {approved}",
                    metadata={
                        "risk_score_id": str(risk_score.id),
                        "approved": approved,
                        "original_score": risk_score.total_score,
                        "notes": notes[:500] if notes else "",
                    },
                )
            except Exception as e:
                logger.warning(f"Failed to log manual review: {e}")

            action = "approved" if approved else "not approved"
            return True, f"Review completed. User {action}."

        except Exception as e:
            logger.error(f"Error completing manual review: {e}")
            return False, f"Error completing review: {str(e)}"

    @classmethod
    def get_assessment_summary(cls) -> Dict[str, Any]:
        """
        Get summary statistics for KYC assessments.

        Returns:
            Dict with counts and statistics
        """
        from django.db.models import Avg, Count

        total = KYCRiskScore.objects.count()

        by_status = dict(
            KYCRiskScore.objects.values("assessment_status")
            .annotate(count=Count("id"))
            .values_list("assessment_status", "count")
        )

        by_risk = dict(
            KYCRiskScore.objects.values("risk_level")
            .annotate(count=Count("id"))
            .values_list("risk_level", "count")
        )

        avg_score = KYCRiskScore.objects.aggregate(avg=Avg("total_score"))["avg"] or 0

        pending_reviews = KYCRiskScore.objects.filter(
            requires_manual_review=True, manually_reviewed=False
        ).count()

        open_escalations = KYCEscalation.objects.filter(
            status__in=["open", "in_progress", "pending_info"]
        ).count()

        return {
            "total_assessments": total,
            "by_status": by_status,
            "by_risk_level": by_risk,
            "average_score": round(avg_score, 1),
            "pending_reviews": pending_reviews,
            "open_escalations": open_escalations,
        }
