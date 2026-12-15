import logging
from decimal import ROUND_HALF_UP, Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import consumer_required
from core.choices import INDUSTRY_CHOICES
from core.notify import notify
from kyc.decorators import kyc_required

from .models import (
    BusinessProfile,
    Investment,
    InvestmentOpportunity,
    JobApplication,
    JobOpportunity,
    SavedItem,
)
from .permissions import verified_business_required
from .services.matching_service import MatchingService
from .services.saved_item_service import SavedItemService

logger = logging.getLogger(__name__)
PER_PAGE = 24


def _search_text(request):
    """The search box. PostgreSQL refuses null characters, so they are dropped."""
    return request.GET.get("search", "").replace("\x00", "").strip()


def _page(request, queryset, name):
    """One page of results, under `name` for the template, plus what the page links need."""
    page_obj = Paginator(queryset, PER_PAGE).get_page(request.GET.get("page"))
    other_filters = request.GET.copy()
    other_filters.pop("page", None)
    return {
        name: page_obj,
        "page_obj": page_obj,
        "other_filters": other_filters.urlencode(),
        "search": _search_text(request),
    }


def _still_open(queryset):
    """Offers and jobs that still accept answers."""
    return queryset.filter(status="open").filter(
        Q(deadline__isnull=True) | Q(deadline__gte=timezone.localdate())
    )


def _count_view(item, field):
    """Add one view in the database, so two visitors at once both count."""
    type(item).objects.filter(pk=item.pk).update(**{field: F(field) + 1})
    setattr(item, field, getattr(item, field) + 1)


@kyc_required
def browse_businesses(request):
    businesses = BusinessProfile.objects.select_related("user").order_by("company_name", "pk")
    industry = request.GET.get("industry", "").replace("\x00", "")
    funding_stage = request.GET.get("funding_stage")
    search = _search_text(request)

    if industry:
        businesses = businesses.filter(industry__icontains=industry)
    if funding_stage in dict(BusinessProfile.FUNDING_STAGE_CHOICES):
        businesses = businesses.filter(funding_stage=funding_stage)
    if search:
        businesses = businesses.filter(
            Q(company_name__icontains=search) | Q(industry__icontains=search)
        )

    context = {
        **_page(request, businesses, "businesses"),
        "industries": INDUSTRY_CHOICES,
        "selected_industry": industry,
    }
    return render(request, "marketplace/browse_businesses.html", context)


@kyc_required
def browse_opportunities(request):
    opportunities = _still_open(InvestmentOpportunity.objects.all())
    industry = request.GET.get("industry", "").replace("\x00", "")
    search = _search_text(request)

    if industry:
        opportunities = opportunities.filter(industry__icontains=industry)
    if search:
        opportunities = opportunities.filter(
            Q(title__icontains=search) | Q(description__icontains=search)
        )

    context = {
        **_page(request, opportunities, "opportunities"),
        "industries": INDUSTRY_CHOICES,
        "selected_industry": industry,
    }
    return render(request, "marketplace/browse_opportunities.html", context)


def browse_jobs(request):
    jobs = _still_open(JobOpportunity.objects.all())
    job_type = request.GET.get("job_type")
    search = _search_text(request)

    if job_type in dict(JobOpportunity.JOB_TYPE_CHOICES):
        jobs = jobs.filter(job_type=job_type)
    if search:
        jobs = jobs.filter(
            Q(title__icontains=search)
            | Q(description__icontains=search)
            | Q(location__icontains=search)
        )

    context = {
        **_page(request, jobs, "jobs"),
        "job_types": JobOpportunity.JOB_TYPE_CHOICES,
        "selected_job_type": job_type,
    }
    return render(request, "marketplace/browse_jobs.html", context)


def business_detail(request, business_id):
    business = get_object_or_404(
        BusinessProfile.objects.select_related("user"), user_id=business_id
    )
    _count_view(business, "profile_views")
    context = {
        "business": business,
        "opportunities": _still_open(InvestmentOpportunity.objects.filter(business=business.user)),
        "jobs": _still_open(JobOpportunity.objects.filter(business=business.user)),
        "is_saved": request.user.is_authenticated
        and SavedItemService.is_saved(request.user, business),
        "can_open_documents": _can_open_business_files(request.user, business),
    }
    return render(request, "marketplace/business_detail.html", context)


def _can_open_business_files(user, business):
    from core.media import can_open

    files = [business.business_plan, business.pitch_deck, business.financial_statements]
    return any(file and can_open(user, file.name) for file in files)


@kyc_required
def opportunity_detail(request, slug):
    opportunity = get_object_or_404(
        InvestmentOpportunity.objects.select_related("business"), slug=slug
    )
    _count_view(opportunity, "views")
    context = {
        "opportunity": opportunity,
        "is_saved": SavedItemService.is_saved(request.user, opportunity),
        "is_owner": opportunity.business_id == request.user.pk,
    }
    return render(request, "marketplace/opportunity_detail.html", context)


def job_detail(request, slug):
    job = get_object_or_404(JobOpportunity.objects.select_related("business"), slug=slug)
    _count_view(job, "views")
    signed_in = request.user.is_authenticated
    context = {
        "job": job,
        "has_applied": signed_in
        and JobApplication.objects.filter(job=job, applicant=request.user).exists(),
        "is_saved": signed_in and SavedItemService.is_saved(request.user, job),
        "is_owner": job.business_id == request.user.pk,
    }
    return render(request, "marketplace/job_detail.html", context)


@login_required
@consumer_required
def apply_job(request, slug):
    """Send an application for a job."""
    from .forms import JobApplicationForm

    job = get_object_or_404(JobOpportunity.objects.select_related("business"), slug=slug)
    if job.business_id == request.user.pk:
        messages.error(request, "You cannot apply for your own job.")
        return redirect(job)
    if JobApplication.objects.filter(job=job, applicant=request.user).exists():
        messages.info(request, "You have already applied for this job.")
        return redirect("marketplace:my_applications")
    if not job.is_accepting:
        messages.error(request, "This job no longer accepts applications.")
        return redirect(job)

    form = JobApplicationForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        application = form.save(commit=False)
        application.job = job
        application.applicant = request.user
        try:
            with transaction.atomic():
                application.save()
                JobOpportunity.objects.filter(pk=job.pk).update(
                    applications_count=F("applications_count") + 1
                )
        except IntegrityError:  # the button was pressed twice
            return redirect("marketplace:my_applications")
        notify(
            job.business,
            f"New application for {job.title}",
            f"{request.user.get_full_name() or request.user.username} applied for your job "
            f"{job.title}.",
            reverse("marketplace:job_applications", args=[job.slug]),
        )
        messages.success(request, f"Your application for {job.title} was sent.")
        return redirect("marketplace:my_applications")
    return render(request, "marketplace/apply_job.html", {"form": form, "job": job})


@login_required
def my_saved_items(request):
    saved = SavedItem.objects.filter(user=request.user).prefetch_related("content_object")
    # An item disappears from the list when its owner deletes it
    saved_items = [item for item in saved if item.content_object is not None]
    return render(request, "marketplace/my_saved_items.html", {"saved_items": saved_items})


@login_required
def update_business_profile(request):
    """Update business profile"""
    try:
        business_profile = BusinessProfile.objects.get(user=request.user)
    except BusinessProfile.DoesNotExist:
        business_profile = None

    from .forms import BusinessProfileForm

    if request.method == "POST":
        form = BusinessProfileForm(request.POST, request.FILES, instance=business_profile)
        if form.is_valid():
            profile = form.save(commit=False)
            profile.user = request.user
            profile.save()
            messages.success(request, "Business profile updated successfully!")
            return redirect("business_dashboard")
    else:
        form = BusinessProfileForm(instance=business_profile)

    context = {"form": form, "business_profile": business_profile}
    return render(request, "marketplace/update_business_profile.html", context)


@verified_business_required
def post_investment_opportunity(request):
    """Create new investment opportunity"""
    from .forms import InvestmentOpportunityForm

    if request.method == "POST":
        form = InvestmentOpportunityForm(request.POST)
        if form.is_valid():
            opportunity = form.save(commit=False)
            opportunity.business = request.user
            opportunity.status = "open"
            opportunity.save()
            messages.success(request, "Investment opportunity posted successfully!")
            return redirect("marketplace:my_opportunities")
    else:
        form = InvestmentOpportunityForm()

    context = {"form": form}
    return render(request, "marketplace/post_investment_opportunity.html", context)


from payments.decorators import requires_subscription_feature  # noqa: E402


@verified_business_required
@requires_subscription_feature("bulk_importer")
def upload_opportunities(request):
    """
    Bulk upload investment opportunities via CSV.
    """
    from .services.bulk_import_service import BulkImportService

    if request.method == "POST" and request.FILES.get("csv_file"):
        file = request.FILES["csv_file"]

        # File size check (5MB)
        if file.size > 5 * 1024 * 1024:
            messages.error(request, "File too large. Maximum size is 5MB.")
            return redirect("marketplace:upload_opportunities")

        success, errors, error_msgs = BulkImportService.process_csv(file, request.user)

        if errors == 0:
            messages.success(request, f"Successfully imported {success} opportunities.")
            return redirect("business_dashboard")
        else:
            if success > 0:
                messages.warning(request, f"Imported {success} opportunities with {errors} errors.")
            else:
                messages.error(request, f"Import failed with {errors} errors.")

            for err in error_msgs[:5]:  # Show first 5 errors
                messages.error(request, err)

    return render(request, "marketplace/upload_opportunities.html")


@verified_business_required
def post_job_opportunity(request):
    """Create new job opportunity"""
    from .forms import JobOpportunityForm

    if request.method == "POST":
        form = JobOpportunityForm(request.POST)
        if form.is_valid():
            job = form.save(commit=False)
            job.business = request.user
            job.status = "open"
            job.save()
            messages.success(request, "Job opportunity posted successfully!")
            return redirect("marketplace:my_jobs")
    else:
        form = JobOpportunityForm()

    context = {"form": form}
    return render(request, "marketplace/post_job_opportunity.html", context)


@login_required
def find_investors(request):
    """Investors, for members only. Email addresses are private, so they are not searched."""
    from accounts.models import UserProfile

    investors = (
        UserProfile.objects.filter(category__slug="investor", user__is_active=True)
        .select_related("user", "category")
        .order_by("user__first_name", "user__last_name", "pk")
    )
    search = _search_text(request)
    if search:
        investors = investors.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(company_name__icontains=search)
            | Q(bio__icontains=search)
        )
    return render(
        request, "marketplace/find_investors.html", _page(request, investors, "investors")
    )


# ============================================================================
# AUTHORIZATION-PROTECTED MANAGEMENT VIEWS
# ============================================================================


@login_required
def edit_investment_opportunity(request, slug):
    """Edit investment opportunity - only owner can edit"""
    # Get opportunity and verify ownership
    opportunity = get_object_or_404(InvestmentOpportunity, slug=slug)

    # AUTHORIZATION CHECK: Only the business owner can edit
    if opportunity.business != request.user:
        messages.error(request, "You do not have permission to edit this opportunity.")
        return redirect("marketplace:opportunity_detail", slug=slug)

    from .forms import InvestmentOpportunityForm

    if request.method == "POST":
        form = InvestmentOpportunityForm(request.POST, instance=opportunity)
        if form.is_valid():
            form.save()
            messages.success(request, "Investment opportunity updated successfully!")
            return redirect("marketplace:opportunity_detail", slug=opportunity.slug)
    else:
        form = InvestmentOpportunityForm(instance=opportunity)

    context = {"form": form, "opportunity": opportunity, "is_edit": True}
    return render(request, "marketplace/post_investment_opportunity.html", context)


@login_required
def delete_investment_opportunity(request, slug):
    """Delete investment opportunity - only owner can delete"""
    opportunity = get_object_or_404(InvestmentOpportunity, slug=slug)

    # AUTHORIZATION CHECK: Only the business owner can delete
    if opportunity.business != request.user:
        messages.error(request, "You do not have permission to delete this opportunity.")
        return redirect("marketplace:opportunity_detail", slug=slug)

    if opportunity.investments.exists():
        messages.error(
            request, "This offer has received proposals, so it cannot be deleted. You can close it."
        )
        return redirect("marketplace:my_opportunities")

    if request.method == "POST":
        opportunity.delete()
        messages.success(request, "Investment opportunity deleted successfully!")
        return redirect("marketplace:my_opportunities")

    context = {
        "item": opportunity,
        "kind": "investment offer",
        "back_url": reverse("marketplace:my_opportunities"),
    }
    return render(request, "marketplace/confirm_delete.html", context)


@login_required
def edit_job_opportunity(request, slug):
    """Edit job opportunity - only owner can edit"""
    job = get_object_or_404(JobOpportunity, slug=slug)

    # AUTHORIZATION CHECK: Only the business owner can edit
    if job.business != request.user:
        messages.error(request, "You do not have permission to edit this job.")
        return redirect("marketplace:job_detail", slug=slug)

    from .forms import JobOpportunityForm

    if request.method == "POST":
        form = JobOpportunityForm(request.POST, instance=job)
        if form.is_valid():
            form.save()
            messages.success(request, "Job opportunity updated successfully!")
            return redirect("marketplace:job_detail", slug=job.slug)
    else:
        form = JobOpportunityForm(instance=job)

    context = {"form": form, "job": job, "is_edit": True}
    return render(request, "marketplace/post_job_opportunity.html", context)


@login_required
def delete_job_opportunity(request, slug):
    """Delete job opportunity - only owner can delete"""
    job = get_object_or_404(JobOpportunity, slug=slug)

    # AUTHORIZATION CHECK: Only the business owner can delete
    if job.business != request.user:
        messages.error(request, "You do not have permission to delete this job.")
        return redirect("marketplace:job_detail", slug=slug)

    if request.method == "POST":
        job.delete()
        messages.success(request, "Job opportunity deleted successfully!")
        return redirect("marketplace:my_jobs")

    context = {
        "item": job,
        "kind": "job",
        "applications": job.applications.count(),
        "back_url": reverse("marketplace:my_jobs"),
    }
    return render(request, "marketplace/confirm_delete.html", context)


def _set_open(request, item, back):
    """Close an offer or job, or open it again."""
    item.status = "closed" if item.status == "open" else "open"
    item.save(update_fields=["status", "updated_at"])
    state = "is open again" if item.status == "open" else "is closed and no longer listed"
    messages.success(request, f"{item.title} {state}.")
    return redirect(back)


@login_required
@require_POST
def toggle_opportunity(request, slug):
    item = get_object_or_404(InvestmentOpportunity, slug=slug, business=request.user)
    return _set_open(request, item, "marketplace:my_opportunities")


@login_required
@require_POST
def toggle_job(request, slug):
    item = get_object_or_404(JobOpportunity, slug=slug, business=request.user)
    return _set_open(request, item, "marketplace:my_jobs")


@login_required
def my_opportunities(request):
    """View user's own investment opportunities"""
    # Only show opportunities owned by the current user
    opportunities = InvestmentOpportunity.objects.filter(business=request.user).annotate(
        waiting=Count("investments", filter=Q(investments__status="pending_approval"))
    )
    context = {"opportunities": opportunities}
    return render(request, "marketplace/my_opportunities.html", context)


@login_required
def my_jobs(request):
    """View user's own job postings"""
    # Only show jobs owned by the current user
    jobs = JobOpportunity.objects.filter(business=request.user).annotate(
        received=Count("applications")
    )
    context = {"jobs": jobs}
    return render(request, "marketplace/my_jobs.html", context)


@login_required
def my_applications(request):
    """View user's own job applications"""
    # Only show applications submitted by the current user
    applications = JobApplication.objects.filter(applicant=request.user).select_related(
        "job", "job__business"
    )
    context = {"applications": applications}
    return render(request, "marketplace/my_applications.html", context)


@login_required
def job_applications(request, slug):
    """View applications for a job - only job owner can view"""
    job = get_object_or_404(JobOpportunity, slug=slug)

    # AUTHORIZATION CHECK: Only the job owner can view applications
    if job.business != request.user:
        messages.error(request, "You do not have permission to view these applications.")
        return redirect("marketplace:job_detail", slug=slug)

    applications = JobApplication.objects.filter(job=job).select_related("applicant")
    context = {
        "job": job,
        "applications": applications,
        "status_choices": [c for c in JobApplication.STATUS_CHOICES if c[0] != "withdrawn"],
    }
    return render(request, "marketplace/job_applications.html", context)


@login_required
def update_application_status(request, application_id):
    """Update job application status - only job owner can update"""
    application = get_object_or_404(JobApplication, id=application_id)

    # AUTHORIZATION CHECK: Only the job owner can update application status
    if application.job.business != request.user:
        messages.error(request, "You do not have permission to update this application.")
        return redirect("business_dashboard")

    if request.method == "POST":
        new_status = request.POST.get("status")
        if new_status in dict(JobApplication.STATUS_CHOICES) and new_status != "withdrawn":
            application.status = new_status
            application.save(update_fields=["status", "updated_at"])
            label = application.get_status_display()
            notify(
                application.applicant,
                f"Your application for {application.job.title}",
                f"The status of your application for {application.job.title} is now: {label}.",
                reverse("marketplace:my_applications"),
            )
            messages.success(request, f"Application status updated to {label}.")
        else:
            messages.error(request, "Invalid status.")

    return redirect("marketplace:job_applications", slug=application.job.slug)


@login_required
def save_item(request):
    """
    AJAX view to save/unsave an item (BusinessProfile, InvestmentOpportunity, or JobOpportunity).
    """
    if request.method != "POST":
        return JsonResponse(
            {"success": False, "message": "Only POST method is allowed"}, status=405
        )

    object_id = request.POST.get("object_id", "")
    model = {
        "businessprofile": BusinessProfile,
        "investmentopportunity": InvestmentOpportunity,
        "jobopportunity": JobOpportunity,
    }.get(request.POST.get("content_type"))
    if not model:
        return JsonResponse({"success": False, "message": "Invalid content type"}, status=400)
    if not object_id.isdecimal() or len(object_id) > 9:
        return JsonResponse({"success": False, "message": "Missing parameters"}, status=400)

    item = get_object_or_404(model, pk=object_id)
    if SavedItemService.save_item(request.user, item):
        saved, message = True, "Item saved successfully!"
    else:
        SavedItemService.unsave_item(request.user, item)
        saved, message = False, "Item removed from your saved items."
    return JsonResponse({"success": True, "message": message, "saved": saved})


@login_required
@kyc_required
def initiate_investment(request, slug):
    """
    Form for investor to start an investment process.
    """
    opportunity = get_object_or_404(InvestmentOpportunity, slug=slug)

    if not opportunity.is_accepting or opportunity.amount_remaining <= 0:
        messages.error(request, "This offer no longer accepts investments.")
        return redirect("marketplace:opportunity_detail", slug=slug)

    # Validation: Can't invest in own business
    if opportunity.business == request.user:
        messages.error(request, "You cannot invest in your own opportunity.")
        return redirect("marketplace:opportunity_detail", slug=slug)

    # Compliance Check: Proactive KYC/Jurisdiction check
    from compliance.services.rules_engine import ComplianceRulesEngine
    from compliance.services.tax_service import TaxService

    jurisdiction_code = TaxService.get_jurisdiction_for_user(request.user)
    is_compliant, reason = ComplianceRulesEngine.check_investment_compliance(
        request.user, Decimal("0"), jurisdiction_code
    )

    if not is_compliant:
        messages.warning(request, f"Compliance check failed: {reason}")
        return redirect("marketplace:opportunity_detail", slug=slug)

    from .forms import InvestmentForm

    if request.method == "POST":
        form = InvestmentForm(request.POST, opportunity=opportunity)
        if form.is_valid():
            investment = form.save(commit=False)
            investment.investor = request.user
            investment.business = opportunity.business
            investment.opportunity = opportunity

            # Calculate Equity Percentage
            # Logic: (Amount / Valuation) * 100 OR (Amount / Amount Seeking) * offered_equity
            # Use specific equity calculation logic:
            # If seeking 1M for 10%, Valuation = 10M.
            # Equity = (Amount / 10M) * 100
            # Simplified: (Amount / Amount Seeking) * Equity Offered

            ratio = investment.amount / opportunity.amount_seeking
            investment.equity_percentage = (ratio * opportunity.equity_percentage).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            )

            investment.status = "pending_approval"
            investment.save()

            notify(
                opportunity.business,
                f"New investment proposal for {opportunity.title}",
                f"{request.user.get_full_name() or request.user.username} proposes to invest "
                f"${investment.amount:,.2f} in {opportunity.title}. Please accept or decline it.",
                reverse("marketplace:investment_proposals"),
            )
            messages.success(
                request,
                f"Investment proposal of ${investment.amount} sent to {opportunity.business.username}!",
            )
            return redirect("payments:investor_dashboard")
    else:
        form = InvestmentForm(opportunity=opportunity)

    context = {"form": form, "opportunity": opportunity}
    return render(request, "marketplace/initiate_investment.html", context)


@login_required
def investment_proposals(request):
    """Proposals this business has received."""
    proposals = Investment.objects.filter(business=request.user).select_related(
        "investor", "opportunity"
    )
    context = {
        "waiting": proposals.filter(status="pending_approval"),
        "answered": proposals.exclude(status="pending_approval"),
    }
    return render(request, "marketplace/investment_proposals.html", context)


@login_required
@require_POST
def answer_proposal(request, investment_id):
    """Accept or decline a proposal. The offer is locked so a round cannot be accepted twice over."""
    from audit.services import AuditService

    answer = request.POST.get("answer")
    if answer not in ("accept", "decline"):
        messages.error(request, "Please choose to accept or decline.")
        return redirect("marketplace:investment_proposals")

    with transaction.atomic():
        proposal = get_object_or_404(Investment, pk=investment_id, business=request.user)
        opportunity = InvestmentOpportunity.objects.select_for_update().get(
            pk=proposal.opportunity_id
        )
        proposal.refresh_from_db()  # as it is now that we hold the lock
        if proposal.status != "pending_approval":
            messages.info(request, "You have already answered this proposal.")
            return redirect("marketplace:investment_proposals")
        if answer == "accept" and proposal.amount > opportunity.amount_remaining:
            messages.error(
                request,
                f"Only ${opportunity.amount_remaining:,.2f} of this round is left, so this "
                "proposal cannot be accepted.",
            )
            return redirect("marketplace:investment_proposals")

        proposal.status = "approved" if answer == "accept" else "rejected"
        if answer == "accept":
            proposal.approval_date = timezone.now()
        proposal.save(update_fields=["status", "approval_date"])
        if opportunity.amount_remaining <= 0:
            opportunity.status = "funded"
            opportunity.save(update_fields=["status", "updated_at"])

    word = "accepted" if answer == "accept" else "declined"
    AuditService.log_event(
        event_type="admin_action",
        description=f"Investment proposal {proposal.pk} {word} by {request.user.username}",
        user=request.user,
        request=request,
        related_object=proposal,
    )
    notify(
        proposal.investor,
        f"Your proposal for {opportunity.title} was {word}",
        f"{request.user.get_full_name() or request.user.username} {word} your proposal of "
        f"${proposal.amount:,.2f} for {opportunity.title}."
        + (" The next step is the contract." if answer == "accept" else ""),
        reverse("payments:investor_dashboard"),
    )
    messages.success(request, f"Proposal {word}. The investor has been told.")
    return redirect("marketplace:investment_proposals")


@login_required
def manual_match_create(request):
    """Staff interface to manually create investor-opportunity matches."""
    from django.contrib import messages

    from accounts.permissions import user_is_staff_member
    from audit.models import AuditLog
    from marketplace.forms import ManualMatchForm

    # Check if user is staff
    if not user_is_staff_member(request.user):
        messages.error(request, "Access denied. Staff privileges required.")
        return redirect("dashboard")

    if request.method == "POST":
        form = ManualMatchForm(request.POST)
        if form.is_valid():
            match = form.save()

            # Log in audit trail
            AuditLog.objects.create(
                user=request.user,
                event_type="admin_action",
                severity="info",
                description=f"Manual match created: {match.investor.username} -> {match.opportunity.title} (ID: {match.id})",
                ip_address=request.META.get("REMOTE_ADDR"),
            )

            messages.success(
                request,
                f"Manual match created: {match.investor.username} matched with {match.opportunity.title}",
            )
            return redirect("marketplace:manual_match_list")
    else:
        form = ManualMatchForm()

    context = {
        "form": form,
        "page_title": "Create Manual Match",
    }
    return render(request, "marketplace/staff/manual_match_form.html", context)


@login_required
def manual_match_list(request):
    """List all manual matches with filtering."""
    from django.contrib import messages

    from accounts.permissions import user_is_staff_member
    from marketplace.models import MatchHistory

    # Check if user is staff
    if not user_is_staff_member(request.user):
        messages.error(request, "Access denied. Staff privileges required.")
        return redirect("dashboard")

    matches = MatchHistory.objects.filter(is_manual_match=True).select_related(
        "investor", "opportunity", "opportunity__business"
    )

    # Filter by investor if provided
    investor_filter = request.GET.get("investor")
    if investor_filter:
        matches = matches.filter(investor__username__icontains=investor_filter)

    context = {
        "matches": matches,
        "page_title": "Manual Matches",
    }
    return render(request, "marketplace/staff/manual_match_list.html", context)


@login_required
@kyc_required
def investor_matches(request):
    """
    Display personalized investment matches for an investor based on their preferences.
    """
    # Check if user is an investor
    profile = getattr(request.user, "profile", None)
    if not profile or not profile.category or profile.category.slug != "investor":
        messages.error(request, "This page is only available to investors.")
        return redirect("dashboard")

    # Get matches from matching service
    matches = MatchingService.get_matches_for_investor(request.user, limit=20)
    has_preferences = MatchingService.has_preferences(request.user)

    context = {
        "matches": matches,
        "has_preferences": has_preferences,
        "page_title": "Your Investment Matches",
    }
    return render(request, "marketplace/investor_matches.html", context)
