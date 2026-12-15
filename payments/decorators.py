from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect
from django.utils import timezone

from .models import UserSubscription


def subscription_required(view_func):
    """
    Decorator to check if the user has an active subscription.
    Redirects to pricing page if no valid subscription found.
    """

    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("login")

        # Check for active subscription
        has_active_sub = UserSubscription.objects.filter(
            user=request.user, status="active", end_date__gte=timezone.now()
        ).exists()

        if not has_active_sub:
            messages.warning(
                request, "This feature requires an active subscription. Please upgrade your plan."
            )
            return redirect("payments:subscription_plans")

        return view_func(request, *args, **kwargs)

    return _wrapped_view


def requires_subscription_feature(feature_code):
    """
    Decorator to check if user's subscription includes a specific feature.
    Usage: @requires_subscription_feature('advanced_analytics')
    """

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("login")

            # Get active subscription
            subscription = (
                UserSubscription.objects.filter(
                    user=request.user, status="active", end_date__gte=timezone.now()
                )
                .select_related("plan")
                .first()
            )

            if not subscription:
                messages.warning(request, "This feature requires an active subscription.")
                return redirect("payments:subscription_plans")

            # Check if feature is enabled
            if not subscription.has_feature(feature_code):
                messages.error(
                    request,
                    f"Your current plan ({subscription.plan.name}) does not include this feature. Please upgrade to access.",
                )
                return redirect("payments:subscription_plans")

            return view_func(request, *args, **kwargs)

        return _wrapped_view

    return decorator
