"""
The numbers and lists on the member dashboards.
"""

from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone


def _open_items(model):
    return model.objects.filter(status="open").filter(
        Q(deadline__isnull=True) | Q(deadline__gte=timezone.localdate())
    )


def recent_activity(user, limit=5):
    """The latest things that happened on this account, newest first."""
    from marketplace.models import Investment, JobApplication
    from payments.models import Transaction

    events = [
        (
            t.created_at,
            f"{t.summary}: {t.amount:,.2f} {t.currency} ({t.get_status_display().lower()})",
            reverse("payments:transaction_history"),
        )
        for t in Transaction.objects.filter(user=user).order_by("-created_at")[:limit]
    ]
    for application in JobApplication.objects.filter(
        Q(applicant=user) | Q(job__business=user)
    ).select_related("job", "applicant")[:limit]:
        if application.applicant_id == user.pk:
            text, page = f"You applied for {application.job.title}", "marketplace:my_applications"
            events.append((application.applied_at, text, reverse(page)))
        else:
            events.append(
                (
                    application.applied_at,
                    f"New application for {application.job.title}",
                    reverse("marketplace:job_applications", args=[application.job.slug]),
                )
            )
    for proposal in Investment.objects.filter(Q(investor=user) | Q(business=user)).select_related(
        "opportunity"
    )[:limit]:
        amount = f"${proposal.amount:,.2f}"
        if proposal.investor_id == user.pk:
            text = f"You proposed {amount} for {proposal.opportunity.title}"
            page = "payments:investor_dashboard"
        else:
            text = f"Proposal of {amount} for {proposal.opportunity.title}"
            page = "marketplace:investment_proposals"
        events.append((proposal.commitment_date, text, reverse(page)))
    events.sort(key=lambda event: event[0], reverse=True)
    return [{"when": when, "text": text, "url": url} for when, text, url in events[:limit]]


def dashboard_numbers(user):
    """Shared by the three member dashboards."""
    from marketplace.models import SavedItem
    from messaging.models import Conversation, Message

    conversations = Conversation.objects.filter(participants=user).exclude(deleted_by=user)
    return {
        "conversation_count": conversations.count(),
        "unread_count": Message.objects.filter(conversation__in=conversations, is_read=False)
        .exclude(sender=user)
        .count(),
        "saved_count": SavedItem.objects.filter(user=user).count(),
        "activity": recent_activity(user),
    }


def business_numbers(user):
    from marketplace.models import (
        BusinessProfile,
        Investment,
        InvestmentOpportunity,
        JobApplication,
        JobOpportunity,
    )

    profile = BusinessProfile.objects.filter(user=user).first()
    offers = InvestmentOpportunity.objects.filter(business=user)
    proposals = Investment.objects.filter(business=user).select_related("investor", "opportunity")
    return {
        "profile_views": profile.profile_views if profile else 0,
        "investor_count": proposals.values("investor").distinct().count(),
        "open_offers": _open_items(InvestmentOpportunity).filter(business=user).count(),
        "offer_views": offers.aggregate(total=Sum("views"))["total"] or 0,
        "open_jobs": _open_items(JobOpportunity).filter(business=user).count(),
        "applications_received": JobApplication.objects.filter(job__business=user).count(),
        "waiting_proposals": proposals.filter(status="pending_approval")[:3],
    }


def investor_numbers(user):
    from marketplace.models import Investment, InvestmentOpportunity

    return {
        "proposal_count": Investment.objects.filter(investor=user).count(),
        "latest_offers": _open_items(InvestmentOpportunity).select_related("business")[:3],
    }


def individual_numbers(user):
    from marketplace.models import JobApplication, JobOpportunity

    return {
        "application_count": JobApplication.objects.filter(applicant=user).count(),
        "latest_jobs": _open_items(JobOpportunity).exclude(applications__applicant=user)[:4],
    }
