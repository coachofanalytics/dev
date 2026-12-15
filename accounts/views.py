import logging
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django_ratelimit.decorators import ratelimit

from kyc.services import RiskAssessmentService
from marketplace.services.matching_service import MatchingService

from . import dashboard_data, email_change
from .forms import EmailAwareLoginForm, InvestmentPreferencesForm, ProfileEditForm
from .models import Category, InvestmentPreferences, Staff, UserProfile
from .permissions import user_has_capability, user_is_executive, user_is_staff_member

logger = logging.getLogger(__name__)


def own_dashboard(category):
    """Send members to the dashboard of their own account type. Staff are sent to theirs."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(request, *args, **kwargs):
            profile = getattr(request.user, "profile", None)
            mine = profile.category.slug if profile and profile.category else "individual"
            if mine not in ("investor", "business"):
                mine = "individual"
            if mine != category or user_is_staff_member(request.user):
                return redirect("dashboard")
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def get_valid_risk_assessment(user):
    """
    Get risk assessment for user, refreshing if data is stale or invalid.

    This ensures recommendations contain valid text, not template syntax.
    """
    import logging

    logger = logging.getLogger(__name__)

    risk_assessment = RiskAssessmentService.get_user_assessment(user)

    # Check if assessment exists and has valid recommendations
    needs_refresh = False

    if risk_assessment is None:
        needs_refresh = True
        logger.info(f"Risk assessment missing for user {user.id}, triggering refresh")
    elif risk_assessment.get("recommendations"):
        # Check for invalid recommendations (template syntax or empty)
        for rec in risk_assessment["recommendations"]:
            if rec and ("{{" in str(rec) or "}}" in str(rec)):
                needs_refresh = True
                logger.info(f"Invalid recommendation found for user {user.id}: {rec}")
                break
    if needs_refresh:
        try:
            logger.info(f"Refreshing risk assessment for user {user.id}")
            RiskAssessmentService.assess_user(user, triggered_by="dashboard_refresh")
            risk_assessment = RiskAssessmentService.get_user_assessment(user)
        except Exception as e:
            logger.error(f"Error refreshing risk assessment for user {user.id}: {e}")

    return risk_assessment


@login_required
def profile(request, username=None):
    """
    Display user profile - accessible to all logged-in users.
    """
    if username:
        user = get_object_or_404(User, username=username)
    else:
        user = request.user

    # Get or create profile for the user
    profile, created = UserProfile.objects.get_or_create(user=user)

    if created and user == request.user:
        messages.info(request, "Profile created. Please complete your profile information.")
        return redirect("edit_profile")

    is_own_profile = request.user == user

    context = {
        "profile_user": user,
        "profile": profile,
        "is_own_profile": is_own_profile,
        # Contact details and the CV are for the member and for staff, not for other members.
        "show_private": is_own_profile or user_is_staff_member(request.user),
    }
    return render(request, "accounts/profile.html", context)


@login_required
def edit_profile(request):
    """
    Edit user profile view - accessible to all logged-in users.
    """
    # Get or create profile for the user
    profile, created = UserProfile.objects.get_or_create(user=request.user)

    if created:
        messages.info(request, "Profile created. Please complete your profile information.")

    if request.method == "POST":
        form = ProfileEditForm(request.POST, request.FILES, instance=profile, user=request.user)
        if form.is_valid():
            form.save()

            # Trigger KYC re-assessment on profile update
            try:
                RiskAssessmentService.assess_user(request.user, triggered_by="profile_update")
            except Exception:
                pass

            messages.success(request, "Your profile has been updated successfully!")
            if form.new_email:
                try:
                    email_change.send_confirmation(request.user, form.new_email)
                    messages.info(
                        request,
                        f"To change your email, open the link we sent to {form.new_email}. "
                        "Until then your current email stays.",
                    )
                except Exception:
                    logger.exception("Could not send an email change confirmation")
                    messages.error(
                        request,
                        "We could not send the email to your new address. Please try later.",
                    )
            return redirect("profile", username=request.user.username)
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = ProfileEditForm(instance=profile, user=request.user)

    context = {
        "form": form,
        "profile": profile,
    }
    return render(request, "accounts/edit_profile.html", context)


@login_required
def confirm_email_change(request, token):
    """Opened from the email sent to the new address."""
    changed, text = email_change.confirm(request.user, token)
    (messages.success if changed else messages.error)(request, text)
    return redirect("settings")


@own_dashboard("investor")
def investor_dashboard(request):
    """
    Dashboard for investors.
    """
    from payments.services.financial_report_service import FinancialReportService
    from payments.services.roi_service import ROIService

    # Get risk assessment (refreshes if invalid data detected)
    risk_assessment = get_valid_risk_assessment(request.user)

    # Get financial data for charts
    fin_data = FinancialReportService.get_investor_dashboard_data(request.user)
    roi_data = ROIService.get_roi_projection(request.user)

    # Prepare Allocation Chart Data
    allocation_labels = [item["opportunity__industry"] for item in fin_data["allocation_chart"]]
    allocation_data = [float(item["total_amount"]) for item in fin_data["allocation_chart"]]

    # Prepare ROI Chart Data
    # For a simple projection, we'll plot current value vs invested over time (if we had time series)
    # OR projected growth for the next 5 years based on current portfolio
    # Let's use the 'investments' list from ROIService which has current ROI per company,
    # But for the "Growth Projection" line chart, let's use the aggregate projection logic
    # We will simulate a 5-year projection based on the TOTAL current value

    current_total_value = roi_data["current_value"]
    invested_total = roi_data["invested_amount"]

    projected_years = [timezone.now().year + i for i in range(6)]  # 0 to 5
    projected_values = []
    invested_baseline = []

    # 20% growth assumption for projection visualization
    growth_rate = Decimal("1.20")

    val = current_total_value
    for _ in range(6):
        projected_values.append(float(val))
        invested_baseline.append(float(invested_total))
        val = val * growth_rate

    # Get investment matches
    matches = MatchingService.get_matches_for_investor(request.user, limit=6)

    context = {
        "profile": request.user.profile,
        "risk_assessment": risk_assessment,
        "matches": matches,
        # Chart Data
        "allocation_labels": allocation_labels,
        "allocation_data": allocation_data,
        "roi_labels": projected_years,
        "roi_projected_data": projected_values,
        "roi_invested_data": invested_baseline,
        "total_invested": fin_data["total_invested"],
        "active_investments_count": fin_data["active_count"],
        **dashboard_data.dashboard_numbers(request.user),
        **dashboard_data.investor_numbers(request.user),
    }
    return render(request, "accounts/dashboards/investor.html", context)


@login_required
def investment_preferences(request):
    """
    View for investors to set/update their investment preferences.
    """
    # Get or create investment preferences for the user
    preferences, created = InvestmentPreferences.objects.get_or_create(user=request.user)

    if request.method == "POST":
        form = InvestmentPreferencesForm(request.POST, instance=preferences)
        if form.is_valid():
            form.save()
            messages.success(request, "Your investment preferences have been saved successfully!")
            return redirect("investment_preferences")
    else:
        form = InvestmentPreferencesForm(instance=preferences)

    context = {
        "form": form,
        "preferences": preferences,
        "is_new": created,
    }
    return render(request, "accounts/investment_preferences.html", context)


@own_dashboard("business")
def business_dashboard(request):
    """
    Dashboard for businesses.
    """
    # Get risk assessment (refreshes if invalid data detected)
    risk_assessment = get_valid_risk_assessment(request.user)

    context = {
        "profile": request.user.profile,
        "risk_assessment": risk_assessment,
        **dashboard_data.dashboard_numbers(request.user),
        **dashboard_data.business_numbers(request.user),
    }
    return render(request, "accounts/dashboards/business.html", context)


@own_dashboard("individual")
def individual_dashboard(request):
    """
    Dashboard for individuals.
    """
    # Get risk assessment (refreshes if invalid data detected)
    risk_assessment = get_valid_risk_assessment(request.user)

    context = {
        "profile": request.user.profile,
        "risk_assessment": risk_assessment,
        **dashboard_data.dashboard_numbers(request.user),
        **dashboard_data.individual_numbers(request.user),
    }
    return render(request, "accounts/dashboards/individual.html", context)


@login_required
def dashboard_redirect(request):
    """
    Generic dashboard redirect based on user's category.
    Redirects to the appropriate category-specific dashboard.

    If onboarding is incomplete, redirects to the next onboarding step.
    """
    # Internal users (staff / executive) use admin dashboards, never the
    # consumer (category) dashboards. Executives are also staff, so check first.
    if user_is_executive(request.user):
        return redirect("audit:executive_dashboard")
    if user_is_staff_member(request.user):
        return redirect("staff_dashboard")

    # Check if onboarding is complete first
    from django.utils import timezone

    from onboarding.models import OnboardingProgress

    try:
        progress = OnboardingProgress.objects.get(user=request.user)
        if not progress.is_complete():
            # Redirect to next onboarding step instead of dashboard
            next_step_url = progress.get_next_step_url()
            if next_step_url:
                return redirect(next_step_url)
            # If no next step URL, proceed to dashboard (shouldn't happen but safe fallback)
    except OnboardingProgress.DoesNotExist:
        # Grandfather existing users - create complete progress
        OnboardingProgress.objects.create(
            user=request.user,
            email_verified=True,
            category_selected=True,
            profile_completed=True,
            completed_at=timezone.now(),
        )

    # Onboarding complete, proceed to category-specific dashboard
    try:
        profile = request.user.profile
        category_slug = profile.category.slug if profile.category else "individual"

        # Map category slug to dashboard URL name
        dashboard_map = {
            "investor": "investor_dashboard",
            "business": "business_dashboard",
            "individual": "individual_dashboard",
        }

        dashboard_name = dashboard_map.get(category_slug, "individual_dashboard")
        return redirect(dashboard_name)
    except Exception:
        # Default to individual dashboard if any error
        return redirect("individual_dashboard")


@method_decorator(ratelimit(key="ip", rate="10/h", method="POST"), name="dispatch")
class CustomLoginView(LoginView):
    """
    Custom login view that redirects users to their category-specific dashboard.
    Rate limited to 10 login attempts per hour per IP.
    Implements session fixation protection and MFA integration.
    """

    template_name = "registration/login.html"
    form_class = EmailAwareLoginForm

    def form_valid(self, form):
        """
        Called when login form is valid.
        Regenerates session ID to prevent session fixation attacks.
        Redirects to MFA verification if user has MFA enabled.
        """
        import logging

        logger = logging.getLogger(__name__)

        # Check MFA BEFORE calling parent (which logs user in)
        user = form.get_user()

        try:
            from accounts.mfa.models import MFADevice

            mfa_device = MFADevice.objects.filter(user=user, is_active=True).first()

            if mfa_device:
                # DON'T login yet - store user ID and redirect to MFA
                # Set session variables BEFORE any session cycling
                self.request.session["mfa_user_id"] = user.id
                self.request.session["mfa_pending"] = True
                self.request.session["mfa_redirect_url"] = self.get_success_url()
                logger.info(f"MFA required for user {user.username}, redirecting to verify")
                return redirect("mfa:verify")
        except Exception as e:
            # If MFA check fails, log but continue with normal login
            logger.warning(f"MFA check failed for user {user.username}: {str(e)}")

        # No MFA - proceed with normal login
        response = super().form_valid(form)

        # SECURITY: Regenerate session ID to prevent session fixation
        # This is critical after successful authentication
        self.request.session.cycle_key()
        logger.info(f"Session regenerated for user {self.request.user.username} after login")

        return response

    def get_success_url(self):
        """
        Redirect to the appropriate dashboard based on user type.
        """
        asked_for = self.get_redirect_url()  # only addresses on this site
        if asked_for:
            return asked_for

        user = self.request.user

        # Check if user is superuser
        if user.is_superuser:
            return "/admin/"

        # Executives (incl. Directors) use the executive dashboard, not the staff one.
        if user_is_executive(user):
            return reverse("audit:executive_dashboard")

        # Check if user is staff
        if hasattr(user, "staff") and user.staff.is_active:
            return "/staff/dashboard/"

        # Regular user - redirect based on category
        if hasattr(user, "profile") and user.profile.category:
            return f"/dashboard/{user.profile.category.slug}/"

        return "/dashboard/"


@login_required
def staff_dashboard(request):
    """
    Dashboard for internal staff members.
    """
    # Staff-area access is centralized in accounts.permissions (single source of truth).
    if not user_is_staff_member(request.user):
        messages.error(request, "You do not have permission to access the staff dashboard.")
        return redirect("home")

    staff = getattr(request.user, "staff", None)
    role = staff.role if staff else None

    # Get statistics
    total_users = User.objects.count()
    total_categories = Category.objects.count()
    total_staff = Staff.objects.filter(is_active=True).count()

    # Category distribution
    category_stats = (
        UserProfile.objects.values("category__name").annotate(count=Count("id")).order_by("-count")
    )

    # Recent users
    recent_users = User.objects.order_by("-date_joined")[:5]

    # KYC review queue
    from kyc.models import KYCDocument

    pending_kyc_count = KYCDocument.objects.filter(status="pending").count()
    under_review_kyc_count = KYCDocument.objects.filter(status="under_review").count()

    context = {
        "staff": staff,
        "role": role,
        "is_executive": user_is_executive(request.user),
        "total_users": total_users,
        "total_categories": total_categories,
        "total_staff": total_staff,
        "category_stats": category_stats,
        "recent_users": recent_users,
        "pending_kyc_count": pending_kyc_count,
        "under_review_kyc_count": under_review_kyc_count,
    }
    return render(request, "accounts/staff_dashboard.html", context)


def valid_date(text):
    """The date if it is one, else an empty string, so a wrong filter is simply ignored."""
    from django.utils.dateparse import parse_date

    try:
        return text.strip() if text and parse_date(text.strip()) else ""
    except ValueError:
        return ""


@login_required
def staff_users_list(request):
    """
    List all users - for staff with can_manage_users permission.
    """
    if not user_has_capability(request.user, "can_manage_users"):
        messages.error(request, "You do not have permission to manage users.")
        return redirect("staff_dashboard")

    qs = User.objects.select_related("profile", "profile__category")

    # Filters
    q = request.GET.get("q", "").replace("\x00", "").strip()
    status = request.GET.get("status", "").strip()
    category_slug = request.GET.get("category", "").strip()
    joined_from = valid_date(request.GET.get("joined_from"))
    joined_to = valid_date(request.GET.get("joined_to"))

    if q:
        from django.db.models import Q

        qs = qs.filter(
            Q(username__icontains=q)
            | Q(email__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
        )

    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)
    elif status == "staff":
        qs = qs.filter(is_staff=True)
    elif status == "superuser":
        qs = qs.filter(is_superuser=True)

    if category_slug:
        if category_slug == "none":
            qs = qs.filter(profile__category__isnull=True)
        else:
            qs = qs.filter(profile__category__slug=category_slug)

    if joined_from:
        qs = qs.filter(date_joined__date__gte=joined_from)
    if joined_to:
        qs = qs.filter(date_joined__date__lte=joined_to)

    # Sorting — whitelist of allowed columns
    SORT_MAP = {
        "id": "id",
        "username": "username",
        "email": "email",
        "category": "profile__category__name",
        "joined": "date_joined",
        "status": "is_active",
    }
    sort = request.GET.get("sort", "joined")
    direction = request.GET.get("dir", "desc")
    sort_field = SORT_MAP.get(sort, "date_joined")
    order_expr = f"-{sort_field}" if direction == "desc" else sort_field
    qs = qs.order_by(order_expr, "id")

    # Pagination
    from django.core.paginator import Paginator

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    # Preserve current query string minus 'page' for pagination links
    querydict = request.GET.copy()
    querydict.pop("page", None)
    base_qs = querydict.urlencode()

    categories_for_filter = Category.objects.filter(is_active=True).order_by("name")

    context = {
        "users": page_obj.object_list,
        "page_obj": page_obj,
        "paginator": paginator,
        "staff": getattr(request.user, "staff", None),
        "q": q,
        "status": status,
        "category_slug": category_slug,
        "joined_from": joined_from,
        "joined_to": joined_to,
        "sort": sort,
        "dir": direction,
        "base_qs": base_qs,
        "categories_for_filter": categories_for_filter,
        "total_count": paginator.count,
    }
    return render(request, "accounts/staff_users_list.html", context)


@login_required
def staff_categories_list(request):
    """
    List all categories - for staff with can_manage_categories permission.
    """
    if not user_has_capability(request.user, "can_manage_categories"):
        messages.error(request, "You do not have permission to manage categories.")
        return redirect("staff_dashboard")

    categories = Category.objects.annotate(user_count=Count("users")).order_by("name")

    context = {
        "categories": categories,
        "staff": getattr(request.user, "staff", None),
    }
    return render(request, "accounts/staff_categories_list.html", context)


@login_required
def user_settings(request):
    """
    User settings page - accessible to all logged-in users.
    Provides access to account settings including password reset.
    """
    # Get or create profile for the user
    profile, created = UserProfile.objects.get_or_create(user=request.user)

    # Determine user type for display
    user_type = None
    if request.user.is_superuser:
        user_type = "Superuser"
    elif hasattr(request.user, "staff") and request.user.staff.is_active:
        role = request.user.staff.role
        user_type = f"Staff - {role.name}" if role else "Staff"
    elif profile.category:
        user_type = profile.category.name

    context = {
        "profile": profile,
        "user_type": user_type,
    }
    return render(request, "accounts/settings.html", context)
