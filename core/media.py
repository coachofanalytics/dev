"""
Uploaded files. Profile photos are public; everything else is private and is only given to the
people who need it: the owner, the reviewing staff, and the other side of the same business.
Anyone else gets a 404, so the answer does not reveal whether a file exists.
"""

import mimetypes
import posixpath
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404, HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.permissions import user_is_staff_member

PUBLIC_FOLDERS = ("profile_images/",)
# Shown in the browser; every other type is downloaded, so an uploaded page can never run here.
INLINE_TYPES = ("application/pdf", "image/jpeg", "image/png", "image/gif")


def _kyc(user, path):
    from kyc.models import KYCDocument
    from kyc.permissions import can_review_kyc

    document = KYCDocument.objects.filter(document_file=path).first()
    return document and (document.user_id == user.id or can_review_kyc(user))


def _profile_document(user, path):
    from accounts.models import UserProfile

    profile = UserProfile.objects.filter(document=path).first()
    return profile and (profile.user_id == user.id or user_is_staff_member(user))


def _business_document(user, path):
    from django.db.models import Q

    from kyc.permissions import is_identity_verified
    from marketplace.models import BusinessProfile

    business = BusinessProfile.objects.filter(
        Q(business_plan=path) | Q(pitch_deck=path) | Q(financial_statements=path)
    ).first()
    if not business:
        return False
    if business.user_id == user.id or user_is_staff_member(user):
        return True
    category = getattr(getattr(user, "profile", None), "category", None)
    return bool(category and category.slug == "investor" and is_identity_verified(user))


def _job_application(user, path):
    from marketplace.models import JobApplication

    application = JobApplication.objects.filter(resume=path).select_related("job").first()
    return application and (
        user.id in (application.applicant_id, application.job.business_id)
        or user_is_staff_member(user)
    )


def _contract(user, path):
    from marketplace.models import Investment

    investment = Investment.objects.filter(contract_document=path).first()
    return investment and (
        user.id in (investment.investor_id, investment.business_id) or user_is_staff_member(user)
    )


def _dispute_evidence(user, path):
    from payments.models import PaymentDispute

    dispute = PaymentDispute.objects.filter(dispute_id=path.split("/")[1]).first()
    return dispute and (dispute.user_id == user.id or user_is_staff_member(user))


RULES = {
    "kyc_documents/": _kyc,
    "user_documents/": _profile_document,
    "business_documents/": _business_document,
    "job_applications/": _job_application,
    "investment_contracts/": _contract,
    "disputes/": _dispute_evidence,
}


def can_open(user, path):
    """True if this user may open this upload."""
    if path.startswith(PUBLIC_FOLDERS):
        return True
    if not user.is_authenticated:
        return False
    for folder, rule in RULES.items():
        if path.startswith(folder):
            return bool(rule(user, path))
    return False


@never_cache
@require_safe
def uploaded_file(request, path):
    if posixpath.normpath(path) != path or path.startswith("/"):
        raise Http404
    if not can_open(request.user, path):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        raise Http404

    content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
    if settings.MEDIA_ACCEL_REDIRECT:
        # nginx sends the file from its internal /protected-media/ location.
        response = HttpResponse(content_type=content_type)
        response["X-Accel-Redirect"] = "/protected-media/" + quote(path)
    else:
        if not default_storage.exists(path):
            raise Http404
        response = FileResponse(default_storage.open(path), content_type=content_type)
    kind = "inline" if content_type in INLINE_TYPES else "attachment"
    response["Content-Disposition"] = f"{kind}; filename*=UTF-8''{quote(posixpath.basename(path))}"
    response["X-Content-Type-Options"] = "nosniff"
    return response
