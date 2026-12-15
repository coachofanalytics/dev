"""
Who may publish on the marketplace: business accounts whose identity was approved by staff.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from kyc.permissions import is_identity_verified


def is_business_account(user):
    category = getattr(getattr(user, "profile", None), "category", None)
    return bool(category and category.slug == "business")


def verified_business_required(view_func):
    @wraps(view_func)
    @login_required
    def wrapped(request, *args, **kwargs):
        if not is_business_account(request.user):
            messages.error(request, "Only business accounts can publish investments and jobs.")
            return redirect("dashboard")
        if not is_identity_verified(request.user):
            messages.warning(
                request,
                "Please upload your identity documents first. You can publish as soon as our team "
                "has approved them.",
            )
            return redirect("kyc:upload")
        return view_func(request, *args, **kwargs)

    return wrapped
