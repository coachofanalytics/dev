"""
KYC Forms with Document-Specific Fields for OCR Processing

Each document type has specific fields based on international standards:
- National ID: Based on national ID card standards (varies by country)
- Passport: ICAO 9303 standard (Machine Readable Travel Documents)
- Driver's License: ISO/IEC 18013 standard
- Business Registration: Company registration certificate standards
- Tax Certificate: Tax authority registration formats
- Proof of Address: Utility bill/bank statement address verification
- Bank Statement: Financial document standards
"""

from django import forms

from .models import KYCDocument

# Document-specific field configurations for OCR
DOCUMENT_FIELD_CONFIG = {
    "national_id": {
        "fields": [
            "id_number",
            "full_name",
            "date_of_birth",
            "gender",
            "nationality",
            "issue_date",
            "expiry_date",
            "issuing_authority",
            "place_of_birth",
            "address",
        ],
        "required": ["id_number", "full_name", "date_of_birth"],
        "label": "National ID Card",
        "ocr_zones": ["front", "back"],
    },
    "passport": {
        "fields": [
            "passport_number",
            "surname",
            "given_names",
            "nationality",
            "date_of_birth",
            "sex",
            "place_of_birth",
            "issue_date",
            "expiry_date",
            "issuing_authority",
            "mrz_line1",
            "mrz_line2",
        ],
        "required": ["passport_number", "surname", "given_names", "date_of_birth", "expiry_date"],
        "label": "Passport",
        "ocr_zones": ["photo_page", "mrz"],
    },
    "drivers_license": {
        "fields": [
            "license_number",
            "full_name",
            "date_of_birth",
            "address",
            "issue_date",
            "expiry_date",
            "issuing_authority",
            "license_class",
            "restrictions",
            "endorsements",
        ],
        "required": ["license_number", "full_name", "date_of_birth", "expiry_date"],
        "label": "Driver's License",
        "ocr_zones": ["front", "back"],
    },
    "business_registration": {
        "fields": [
            "registration_number",
            "company_name",
            "registration_date",
            "business_type",
            "registered_address",
            "directors",
            "share_capital",
            "business_activity",
            "issuing_authority",
        ],
        "required": ["registration_number", "company_name", "registration_date"],
        "label": "Business Registration Certificate",
        "ocr_zones": ["certificate"],
    },
    "tax_certificate": {
        "fields": [
            "tax_id_number",
            "taxpayer_name",
            "tax_type",
            "registration_date",
            "valid_from",
            "valid_to",
            "issuing_authority",
            "tax_office",
            "business_address",
        ],
        "required": ["tax_id_number", "taxpayer_name", "registration_date"],
        "label": "Tax Registration Certificate",
        "ocr_zones": ["certificate"],
    },
    "proof_of_address": {
        "fields": [
            "account_holder_name",
            "service_address",
            "billing_date",
            "account_number",
            "service_provider",
            "utility_type",
        ],
        "required": ["account_holder_name", "service_address", "billing_date"],
        "label": "Proof of Address (Utility Bill)",
        "ocr_zones": ["header", "address_block"],
    },
    "bank_statement": {
        "fields": [
            "account_holder_name",
            "account_number",
            "bank_name",
            "branch",
            "statement_period_from",
            "statement_period_to",
            "account_address",
            "opening_balance",
            "closing_balance",
        ],
        "required": ["account_holder_name", "account_number", "bank_name", "statement_period_from"],
        "label": "Bank Statement",
        "ocr_zones": ["header", "account_details"],
    },
    "other": {
        "fields": [
            "document_title",
            "document_number",
            "holder_name",
            "issue_date",
            "expiry_date",
            "issuing_authority",
            "notes",
        ],
        "required": ["document_title", "holder_name"],
        "label": "Other Document",
        "ocr_zones": ["full_document"],
    },
}


class KYCDocumentUploadForm(forms.ModelForm):
    """
    Dynamic form for uploading KYC documents with document-specific fields.
    Fields change based on selected document type for optimal OCR processing.
    """

    # Common fields for all document types
    document_type = forms.ChoiceField(
        choices=KYCDocument.DOCUMENT_TYPE_CHOICES,
        widget=forms.Select(
            attrs={
                "class": "form-select",
                "id": "document_type_select",
                "required": True,
            }
        ),
        label="Document Type",
    )

    document_file = forms.FileField(
        widget=forms.FileInput(
            attrs={
                "class": "form-control",
                "accept": ".pdf,.jpg,.jpeg,.png,.doc,.docx",
                "required": True,
            }
        ),
        help_text="Accepted formats: PDF, JPG, PNG, DOC, DOCX. Max size: 10MB",
        label="Document File",
    )

    # === NATIONAL ID FIELDS ===
    id_number = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., 12345678",
            }
        ),
        label="ID Number",
    )

    # === PASSPORT FIELDS (ICAO 9303 Standard) ===
    passport_number = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., AB1234567",
            }
        ),
        label="Passport Number",
    )
    surname = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "As shown on passport",
            }
        ),
        label="Surname",
    )
    given_names = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "All given names as shown",
            }
        ),
        label="Given Names",
    )
    mrz_line1 = forms.CharField(
        max_length=44,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control font-monospace",
                "placeholder": "P<XXXXSURNAME<<GIVENNAMES<<<<<<<<<<<<<<<<<<",
                "style": "font-family: monospace;",
            }
        ),
        label="MRZ Line 1 (Optional - for verification)",
        help_text="Machine Readable Zone - Top line (44 characters)",
    )
    mrz_line2 = forms.CharField(
        max_length=44,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control font-monospace",
                "placeholder": "AB12345678XXX0101011M2512311<<<<<<<<<<<<<<00",
                "style": "font-family: monospace;",
            }
        ),
        label="MRZ Line 2 (Optional - for verification)",
        help_text="Machine Readable Zone - Bottom line (44 characters)",
    )

    # === DRIVER'S LICENSE FIELDS (ISO 18013) ===
    license_number = forms.CharField(
        max_length=30,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., DL123456789",
            }
        ),
        label="License Number",
    )
    license_class = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., B, C, D, BCE",
            }
        ),
        label="License Class/Category",
    )
    restrictions = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Corrective lenses required",
            }
        ),
        label="Restrictions (if any)",
    )
    endorsements = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Hazmat, Passenger",
            }
        ),
        label="Endorsements (if any)",
    )

    # === BUSINESS REGISTRATION FIELDS ===
    registration_number = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., PVT-ABC123456",
            }
        ),
        label="Registration/Incorporation Number",
    )
    company_name = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Legal company name",
            }
        ),
        label="Company Name",
    )
    business_type = forms.ChoiceField(
        choices=[
            ("", "Select Business Type"),
            ("sole_proprietor", "Sole Proprietorship"),
            ("partnership", "Partnership"),
            ("llc", "Limited Liability Company (LLC)"),
            ("private_ltd", "Private Limited Company"),
            ("public_ltd", "Public Limited Company"),
            ("ngo", "Non-Profit / NGO"),
            ("cooperative", "Cooperative"),
            ("other", "Other"),
        ],
        required=False,
        widget=forms.Select(
            attrs={
                "class": "form-select",
            }
        ),
        label="Business Type",
    )
    directors = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "List directors/shareholders (one per line)",
            }
        ),
        label="Directors/Shareholders",
    )
    share_capital = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., USD 100,000",
            }
        ),
        label="Share Capital",
    )
    business_activity = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Primary business activity",
            }
        ),
        label="Business Activity/Industry",
    )

    # === TAX CERTIFICATE FIELDS ===
    tax_id_number = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., TIN/VAT/GST Number",
            }
        ),
        label="Tax ID Number (TIN/VAT/GST)",
    )
    taxpayer_name = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Name as registered with tax authority",
            }
        ),
        label="Taxpayer Name",
    )
    tax_type = forms.ChoiceField(
        choices=[
            ("", "Select Tax Type"),
            ("income_tax", "Income Tax"),
            ("corporate_tax", "Corporate Tax"),
            ("vat", "VAT/Sales Tax"),
            ("withholding", "Withholding Tax"),
            ("customs", "Customs/Import Duty"),
            ("other", "Other"),
        ],
        required=False,
        widget=forms.Select(
            attrs={
                "class": "form-select",
            }
        ),
        label="Tax Type",
    )
    tax_office = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Registered tax office/branch",
            }
        ),
        label="Tax Office",
    )
    valid_from = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control",
                "type": "date",
            }
        ),
        label="Valid From",
    )
    valid_to = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control",
                "type": "date",
            }
        ),
        label="Valid To",
    )

    # === PROOF OF ADDRESS FIELDS ===
    account_holder_name = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control  ",
                "placeholder": "Name on the bill/statement",
            }
        ),
        label="Account Holder Name",
    )
    service_address = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Full service address as shown on bill",
            }
        ),
        label="Service Address",
    )
    billing_date = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control",
                "type": "date",
            }
        ),
        label="Bill Date",
        help_text="Must be within last 3 months",
    )
    service_provider = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Kenya Power, Safaricom",
            }
        ),
        label="Service Provider",
    )
    utility_type = forms.ChoiceField(
        choices=[
            ("", "Select Utility Type"),
            ("electricity", "Electricity"),
            ("water", "Water"),
            ("gas", "Gas"),
            ("internet", "Internet/Broadband"),
            ("telephone", "Telephone"),
            ("council_tax", "Council Tax/Property Tax"),
            ("other", "Other"),
        ],
        required=False,
        widget=forms.Select(
            attrs={
                "class": "form-select",
            }
        ),
        label="Utility Type",
    )

    # === BANK STATEMENT FIELDS ===
    account_number = forms.CharField(
        max_length=30,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Bank account number",
            }
        ),
        label="Account Number",
    )
    bank_name = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Kenya Commercial Bank",
            }
        ),
        label="Bank Name",
    )
    branch = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Branch name",
            }
        ),
        label="Branch",
    )
    statement_period_from = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control",
                "type": "date",
            }
        ),
        label="Statement Period From",
    )
    statement_period_to = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control",
                "type": "date",
            }
        ),
        label="Statement Period To",
    )
    opening_balance = forms.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "placeholder": "0.00",
            }
        ),
        label="Opening Balance",
    )
    closing_balance = forms.DecimalField(
        max_digits=15,
        decimal_places=2,
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "placeholder": "0.00",
            }
        ),
        label="Closing Balance",
    )

    # === COMMON FIELDS (used by multiple document types) ===
    full_name = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control  ",
                "placeholder": "Full legal name as shown on document",
            }
        ),
        label="Full Name",
    )
    date_of_birth = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control   ",
                "type": "date",
            }
        ),
        label="Date of Birth",
    )
    gender = forms.ChoiceField(
        choices=[
            ("", "Select Gender"),
            ("M", "Male"),
            ("F", "Female"),
            ("X", "Other/Unspecified"),
        ],
        required=False,
        widget=forms.Select(
            attrs={
                "class": "form-select  ",
            }
        ),
        label="Gender",
    )
    nationality = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control  ",
                "placeholder": "e.g., Kenyan, American",
            }
        ),
        label="Nationality",
    )
    place_of_birth = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control  ",
                "placeholder": "City/Town of birth",
            }
        ),
        label="Place of Birth",
    )
    address = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control   ",
                "rows": 2,
                "placeholder": "Residential/Registered address",
            }
        ),
        label="Address",
    )
    issue_date = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control    ",
                "type": "date",
            }
        ),
        label="Issue Date",
    )
    expiry_date = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control   ",
                "type": "date",
            }
        ),
        label="Expiry Date",
    )
    issuing_authority = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control     ",
                "placeholder": "e.g., Government of Kenya, Immigration Dept.",
            }
        ),
        label="Issuing Authority",
    )
    registration_date = forms.DateField(
        required=False,
        widget=forms.DateInput(
            attrs={
                "class": "form-control  ",
                "type": "date",
            }
        ),
        label="Registration Date",
    )

    # === OTHER DOCUMENT FIELDS ===
    document_title = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Title/Name of the document",
            }
        ),
        label="Document Title",
    )
    document_number = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Document reference number",
            }
        ),
        label="Document Number",
    )
    holder_name = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Name of document holder",
            }
        ),
        label="Holder Name",
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 3,
                "placeholder": "Additional notes or description",
            }
        ),
        label="Notes",
    )

    class Meta:
        model = KYCDocument
        fields = ["document_type", "document_file"]

    def clean_document_file(self):
        """Validate uploaded file."""
        file = self.cleaned_data.get("document_file")

        if file:
            # Check file size (10MB max)
            if file.size > 10 * 1024 * 1024:
                raise forms.ValidationError("File size must not exceed 10MB.")

            # Check file extension
            ext = file.name.split(".")[-1].lower()
            allowed_extensions = ["pdf", "jpg", "jpeg", "png", "doc", "docx"]

            if ext not in allowed_extensions:
                raise forms.ValidationError(
                    f"File type .{ext} is not allowed. "
                    f'Allowed types: {", ".join(allowed_extensions)}'
                )

        return file

    def clean(self):
        """Validate required fields based on document type."""
        cleaned_data = super().clean()
        doc_type = cleaned_data.get("document_type")

        if doc_type and doc_type in DOCUMENT_FIELD_CONFIG:
            config = DOCUMENT_FIELD_CONFIG[doc_type]
            required_fields = config.get("required", [])

            for field_name in required_fields:
                if field_name in self.fields:
                    value = cleaned_data.get(field_name)
                    if not value:
                        self.add_error(field_name, f'This field is required for {config["label"]}')

        return cleaned_data

    def get_ocr_data(self):
        """
        Extract document-specific data for OCR comparison.
        Returns a dictionary formatted for OCR matching.
        """
        doc_type = self.cleaned_data.get("document_type")
        if not doc_type or doc_type not in DOCUMENT_FIELD_CONFIG:
            return {}

        config = DOCUMENT_FIELD_CONFIG[doc_type]
        ocr_data = {
            "document_type": doc_type,
            "ocr_zones": config["ocr_zones"],
            "extracted_fields": {},
        }

        for field_name in config["fields"]:
            if field_name in self.cleaned_data:
                value = self.cleaned_data.get(field_name)
                if value:
                    ocr_data["extracted_fields"][field_name] = str(value)

        return ocr_data


class KYCDocumentVerificationForm(forms.ModelForm):
    """Form for staff to verify KYC documents."""

    VERIFICATION_ACTION_CHOICES = [
        ("approve", "Approve"),
        ("reject", "Reject"),
        ("under_review", "Mark Under Review"),
    ]

    action = forms.ChoiceField(
        choices=VERIFICATION_ACTION_CHOICES,
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
        required=True,
        label="Verification Decision",
    )

    class Meta:
        model = KYCDocument
        fields = ["verification_notes"]
        widgets = {
            "verification_notes": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Enter notes about your decision...",
                }
            ),
        }

    def clean(self):
        """Validate that notes are provided for rejection."""
        cleaned_data = super().clean()
        action = cleaned_data.get("action")
        notes = cleaned_data.get("verification_notes")

        if action == "reject" and not notes:
            raise forms.ValidationError(
                "Verification notes are required when rejecting a document."
            )

        return cleaned_data
