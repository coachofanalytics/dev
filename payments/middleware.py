from django.utils import timezone

from .models import UserSubscription


class SubscriptionEnforcementMiddleware:
    """
    Middleware to attach subscription status to the request object.
    Does NOT auto-redirect, just makes `request.subscription` available.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            # Efficiently fetch active subscription
            # We assume one active subscription per user for simplicity, or take the latest
            sub = (
                UserSubscription.objects.filter(
                    user=request.user, status="active", end_date__gte=timezone.now()
                )
                .select_related("plan")
                .order_by("-end_date")
                .first()
            )

            request.subscription = sub
        else:
            request.subscription = None

        response = self.get_response(request)
        return response
