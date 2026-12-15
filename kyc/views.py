"""
KYC Views
Document upload, listing, and verification views
"""

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render

from accounts.permissions import consumer_required

from .forms import KYCDocumentUploadForm, KYCDocumentVerificationForm
from .models import KYCDocument
from .permissions import can_review_kyc
from .services import DocumentService, VerificationService

logger = logging.getLogger(__name__)


@login_required
@consumer_required
def upload_document(request):
    """Upload a KYC document with document-specific fields for OCR processing."""
    # Check if user is already fully verified
    verification_status = DocumentService.check_user_verification_status(request.user)
    if verification_status.get("is_fully_verified"):
        messages.info(
            request, "Your KYC is already fully verified. No additional documents needed."
        )
        return redirect("kyc:my_documents")

    if request.method == "POST":
        form = KYCDocumentUploadForm(request.POST, request.FILES)

        if form.is_valid():
            try:
                # Extract OCR data from the form
                ocr_data = form.get_ocr_data()

                # Get common fields that might be used
                document_number = ""
                issue_date = None
                expiry_date = None
                issuing_authority = ""

                doc_type = form.cleaned_data["document_type"]

                # Map document-specific fields to common fields
                if doc_type == "national_id":
                    document_number = form.cleaned_data.get("id_number", "")
                    issue_date = form.cleaned_data.get("issue_date")
                    expiry_date = form.cleaned_data.get("expiry_date")
                    issuing_authority = form.cleaned_data.get("issuing_authority", "")
                elif doc_type == "passport":
                    document_number = form.cleaned_data.get("passport_number", "")
                    issue_date = form.cleaned_data.get("issue_date")
                    expiry_date = form.cleaned_data.get("expiry_date")
                    issuing_authority = form.cleaned_data.get("issuing_authority", "")
                elif doc_type == "drivers_license":
                    document_number = form.cleaned_data.get("license_number", "")
                    issue_date = form.cleaned_data.get("issue_date")
                    expiry_date = form.cleaned_data.get("expiry_date")
                    issuing_authority = form.cleaned_data.get("issuing_authority", "")
                elif doc_type == "business_registration":
                    document_number = form.cleaned_data.get("registration_number", "")
                    issue_date = form.cleaned_data.get("registration_date")
                    issuing_authority = form.cleaned_data.get("issuing_authority", "")
                elif doc_type == "tax_certificate":
                    document_number = form.cleaned_data.get("tax_id_number", "")
                    issue_date = form.cleaned_data.get("registration_date")
                    expiry_date = form.cleaned_data.get("valid_to")
                    issuing_authority = form.cleaned_data.get("issuing_authority", "")
                elif doc_type == "proof_of_address":
                    issue_date = form.cleaned_data.get("billing_date")
                    issuing_authority = form.cleaned_data.get("service_provider", "")
                elif doc_type == "bank_statement":
                    document_number = form.cleaned_data.get("account_number", "")
                    issue_date = form.cleaned_data.get("statement_period_from")
                    expiry_date = form.cleaned_data.get("statement_period_to")
                    issuing_authority = form.cleaned_data.get("bank_name", "")
                elif doc_type == "other":
                    document_number = form.cleaned_data.get("document_number", "")
                    issue_date = form.cleaned_data.get("issue_date")
                    expiry_date = form.cleaned_data.get("expiry_date")
                    issuing_authority = form.cleaned_data.get("issuing_authority", "")

                document = DocumentService.upload_document(
                    user=request.user,
                    document_type=doc_type,
                    document_file=request.FILES["document_file"],
                    document_number=document_number,
                    issue_date=issue_date,
                    expiry_date=expiry_date,
                    issuing_authority=issuing_authority,
                    ocr_data=ocr_data,  # Pass OCR data to service
                )

                if document.status == "rejected":
                    messages.error(
                        request,
                        "Document upload failed: File did not pass security scan. "
                        "Please ensure the file is not corrupted or infected.",
                    )
                else:
                    messages.success(
                        request,
                        f"{document.get_document_type_display()} uploaded successfully! "
                        "It will be reviewed by our team shortly.",
                    )

                return redirect("kyc:my_documents")

            except ValueError as e:
                messages.error(request, str(e))
            except Exception:
                logger.exception("Request failed: %s", request.path)
                messages.error(
                    request, "Something went wrong on our side. Please try again in a few minutes."
                )

        else:
            # Form is invalid - show errors to user
            error_fields = []
            for field, errors in form.errors.items():
                if field == "__all__":
                    for error in errors:
                        messages.error(request, error)
                else:
                    label = form.fields[field].label or field
                    for error in errors:
                        error_fields.append(f"{label}: {error}")
            if error_fields:
                messages.error(
                    request, "Please fix the following errors: " + "; ".join(error_fields)
                )

    else:
        form = KYCDocumentUploadForm()

    return render(
        request,
        "kyc/upload.html",
        {
            "form": form,
            "page_title": "Upload KYC Document",
        },
    )


@login_required
@consumer_required
def my_documents(request):
    """List user's KYC documents."""
    documents = DocumentService.get_user_documents(request.user)
    verification_status = DocumentService.check_user_verification_status(request.user)
    verification_level = VerificationService.get_user_verification_level(request.user)

    return render(
        request,
        "kyc/my_documents.html",
        {
            "documents": documents,
            "verification_status": verification_status,
            "verification_level": verification_level,
            "page_title": "My KYC Documents",
        },
    )


@login_required
@consumer_required
def document_detail(request, document_id):
    """View details of a specific document."""
    document = get_object_or_404(KYCDocument, id=document_id, user=request.user)

    return render(
        request,
        "kyc/document_detail.html",
        {
            "document": document,
            "page_title": f"{document.get_document_type_display()} Details",
        },
    )


@login_required
@consumer_required
def delete_document(request, document_id):
    """Delete a KYC document."""
    document = get_object_or_404(KYCDocument, id=document_id, user=request.user)

    if request.method == "POST":
        try:
            DocumentService.delete_document(document, request.user)
            messages.success(request, "Document deleted successfully.")
        except Exception:
            logger.exception("Request failed: %s", request.path)
            messages.error(
                request, "Something went wrong on our side. Please try again in a few minutes."
            )

    return redirect("kyc:my_documents")


@user_passes_test(can_review_kyc)
def staff_review_list(request):
    """Staff view: List documents pending review."""
    status_filter = request.GET.get("status", "")
    document_type_filter = request.GET.get("document_type", "")

    documents = DocumentService.get_pending_documents()

    if status_filter:
        documents = documents.filter(status=status_filter)

    if document_type_filter:
        documents = documents.filter(document_type=document_type_filter)

    # Pagination
    paginator = Paginator(documents, 20)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(
        request,
        "kyc/staff_review_list.html",
        {
            "page_obj": page_obj,
            "status_filter": status_filter,
            "document_type_filter": document_type_filter,
            "page_title": "KYC Document Review",
        },
    )


@user_passes_test(can_review_kyc)
def staff_review_document(request, document_id):
    """Staff view: Review and verify a document."""
    document = get_object_or_404(KYCDocument, id=document_id)

    if request.method == "POST":
        form = KYCDocumentVerificationForm(request.POST, instance=document)

        if form.is_valid():
            action = form.cleaned_data["action"]
            notes = form.cleaned_data.get("verification_notes", "")

            try:
                if action == "approve":
                    VerificationService.approve_document(document, request.user, notes)
                    messages.success(request, f"Document approved for {document.user.username}")

                elif action == "reject":
                    VerificationService.reject_document(document, request.user, notes)
                    messages.warning(request, f"Document rejected for {document.user.username}")

                elif action == "under_review":
                    VerificationService.mark_under_review(document, request.user)
                    messages.info(request, "Document marked as under review")

                return redirect("kyc:staff_review_list")

            except Exception:
                logger.exception("Request failed: %s", request.path)
                messages.error(
                    request, "Something went wrong on our side. Please try again in a few minutes."
                )

    else:
        form = KYCDocumentVerificationForm()

    # Get user's other documents for context
    user_documents = DocumentService.get_user_documents(document.user)
    verification_level = VerificationService.get_user_verification_level(document.user)

    return render(
        request,
        "kyc/staff_review_document.html",
        {
            "document": document,
            "form": form,
            "user_documents": user_documents,
            "verification_level": verification_level,
            "page_title": f"Review Document - {document.user.username}",
        },
    )


@login_required
@consumer_required
def verification_status(request):
    """Show user's verification status and level."""
    verification_status = DocumentService.check_user_verification_status(request.user)
    verification_level = VerificationService.get_user_verification_level(request.user)

    return render(
        request,
        "kyc/verification_status.html",
        {
            "verification_status": verification_status,
            "verification_level": verification_level,
            "page_title": "Verification Status",
        },
    )


@user_passes_test(can_review_kyc)
def staff_escalation_list(request):
    """Staff view: List KYC escalations."""
    from .models import KYCEscalation

    status_filter = request.GET.get("status", "open")
    priority_filter = request.GET.get("priority", "")

    escalations = (
        KYCEscalation.objects.all().select_related("user", "risk_score").order_by("-created_at")
    )

    if status_filter:
        escalations = escalations.filter(status=status_filter)

    if priority_filter:
        escalations = escalations.filter(priority=priority_filter)

    # Pagination
    paginator = Paginator(escalations, 20)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(
        request,
        "kyc/staff_escalation_list.html",
        {
            "page_obj": page_obj,
            "status_filter": status_filter,
            "priority_filter": priority_filter,
            "page_title": "KYC Escalations",
        },
    )


@user_passes_test(can_review_kyc)
def staff_resolve_escalation(request, escalation_id):
    """Staff view: Resolve a specific escalation."""
    from .models import KYCEscalation

    escalation = get_object_or_404(KYCEscalation, id=escalation_id)

    if request.method == "POST":
        action = request.POST.get("action")
        notes = request.POST.get("resolution_notes", "")

        if action == "resolve":
            escalation.resolve(request.user, notes)
            messages.success(request, "Escalation resolved successfully.")
            return redirect("kyc:staff_escalation_list")

        elif action == "assign":
            escalation.assign(request.user)
            messages.success(request, "Escalation assigned to you.")
            return redirect("kyc:staff_resolve_escalation", escalation_id=escalation.id)

    return render(
        request,
        "kyc/staff_resolve_escalation.html",
        {
            "escalation": escalation,
            "page_title": f"Resolve Escalation #{escalation.id}",
        },
    )
