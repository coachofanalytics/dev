"""
"My data" page: download everything we hold, or ask for the account to be deleted.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from accounts.permissions import consumer_required
from audit.services import AuditService

from .models import DataDeletionRequest
from .services.data_deletion_service import DataDeletionService
from .services.data_export_service import DataExportService

WAITING = ["pending", "grace_period", "processing"]


@login_required
@consumer_required
def my_data(request):
    wallet = getattr(request.user, "wallet", None)
    context = {
        "deletion": DataDeletionRequest.objects.filter(
            user=request.user, status__in=WAITING
        ).first(),
        "wallet": wallet,
        "has_money": bool(wallet and wallet.balance > 0),
        "grace_days": DataDeletionService.GRACE_PERIOD_DAYS,
        "has_password": request.user.has_usable_password(),
    }
    return render(request, "gdpr/my_data.html", context)


@login_required
@consumer_required
@require_POST
@ratelimit(key="user", rate="5/h", method="POST", block=False)
def download_my_data(request):
    if request.limited:
        messages.error(
            request, "You have downloaded your data several times. Try again in an hour."
        )
        return redirect("my_data")
    AuditService.log_event(
        event_type="data_exported",
        description=f"{request.user.username} downloaded their data",
        user=request.user,
        request=request,
    )
    response = HttpResponse(
        DataExportService.export_to_json(request.user), content_type="application/json"
    )
    response["Content-Disposition"] = (
        f'attachment; filename="biashara-bridges-my-data-{timezone.localdate()}.json"'
    )
    return response


@login_required
@consumer_required
@require_POST
def request_deletion(request):
    wallet = getattr(request.user, "wallet", None)
    if wallet and wallet.balance > 0:
        messages.error(request, "Your wallet is not empty. Please use or send the money first.")
    elif request.user.has_usable_password() and not request.user.check_password(
        request.POST.get("password", "")
    ):
        messages.error(request, "That password is not correct. Nothing was changed.")
    elif request.POST.get("confirm") != "DELETE":
        messages.error(request, "Please type DELETE to confirm. Nothing was changed.")
    else:
        try:
            deletion = DataDeletionService.create_deletion_request(request.user)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(
                request,
                f"Your account will be deleted on {deletion.scheduled_deletion_at:%d %B %Y}. "
                "You can stop this on this page until then.",
            )
    return redirect("my_data")


@login_required
@consumer_required
@require_POST
def cancel_deletion(request):
    try:
        DataDeletionService.cancel_deletion_request(request.user)
        messages.success(request, "Your account stays. The deletion was cancelled.")
    except ValidationError as error:
        messages.error(request, error.messages[0])
    return redirect("my_data")
