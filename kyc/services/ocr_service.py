import logging
import re
from datetime import date, datetime

import pytesseract
from django.conf import settings
from pdf2image import convert_from_path
from PIL import Image, ImageEnhance, ImageFilter
from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

# Configure pytesseract path if on Windows and not in PATH
if hasattr(settings, "TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD


# ---------------------------------------------------------------------------
# Country-specific document templates
# ---------------------------------------------------------------------------

KENYA_ID_PATTERNS = {
    "id_number": r"\b\d{7,8}\b",
    "serial_number": r"(?:SERIAL\s*NO?[:\s.]*|SER\s*NO[:\s.]*)(\d{6,10})",
    "date_of_birth": r"(?:D\.?O\.?B\.?|DATE\s+OF\s+BIRTH)[:\s]*(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4})",
    "district": r"DISTRICT[:\s]*([A-Z][A-Z\s]{2,30})",
    "gender": r"\b(MALE|FEMALE)\b",
    "full_name": r"(?:NAME|FULL\s+NAME)[:\s]*([A-Z][A-Z\s]{2,50})",
}

UGANDA_ID_PATTERNS = {
    "id_number": r"(?:NIN|ID\s*NO?)[:\s]*([A-Z]{2}\d{7}[A-Z])",
    "date_of_birth": r"(?:Date\s+of\s+Birth|DOB)[:\s]*(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4})",
    "full_name": r"(?:Surname|Family\s+Name)[:\s]*([A-Z][A-Za-z\s]{2,40})",
    "gender": r"\b(Male|Female|M|F)\b",
}

TANZANIA_ID_PATTERNS = {
    "id_number": r"\b\d{20}\b",  # NIDA number - 20 digits
    "date_of_birth": r"(?:Tarehe\s+ya\s+Kuzaliwa|Date\s+of\s+Birth)[:\s]*(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4})",
    "full_name": r"(?:Jina\s+la\s+Ukamilifu|Full\s+Name)[:\s]*([A-Z][A-Z\s]{2,50})",
}

# ICAO Machine Readable Zone (MRZ) patterns for passports
# Line 1: P<COUNTRY<SURNAME<<GIVEN_NAMES
# Line 2: PASSPORT_NO<CHECK<NATIONALITY<DOB<CHECK<SEX<EXPIRY<CHECK<...
PASSPORT_MRZ_PATTERNS = {
    "mrz_line1": r"P[<A-Z]{1}[A-Z]{3}[A-Z<]{39}",
    "mrz_line2": r"[A-Z0-9<]{9}[0-9][A-Z]{3}[0-9]{7}[0-9][MF<][0-9]{7}[0-9][A-Z0-9<]{14}[0-9][0-9]",
    "passport_number": r"\b[A-Z]{1,2}[0-9]{6,9}\b",
    "expiry_date": r"(?:EXPIRY|EXPIR[EY]S?|VALID\s+UNTIL)[:\s]*(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4})",
    "date_of_birth": r"(?:DATE\s+OF\s+BIRTH|DOB|BORN)[:\s]*(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4})",
}

DRIVERS_LICENSE_PATTERNS = {
    "license_number": r"(?:LIC(?:ENCE|ENSE)?\s*(?:NO|#|NUMBER)?)[:\s]*([A-Z0-9]{5,15})",
    "date_of_birth": r"(?:D\.?O\.?B\.?|DATE\s+OF\s+BIRTH|BORN)[:\s]*(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4})",
    "expiry_date": r"(?:EXPIRY|EXP|EXPIRES|VALID\s+TO)[:\s]*(\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4})",
    "full_name": r"(?:NAME|FULL\s+NAME)[:\s]*([A-Z][A-Za-z\s]{2,50})",
    "address": r"(?:ADDRESS|ADDR)[:\s]*([A-Za-z0-9\s,.\-]{10,100})",
}


def _parse_date(date_str):
    """Parse a date string using multiple common formats. Returns date or None."""
    if not date_str:
        return None
    formats = ["%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y"]
    for fmt in formats:
        try:
            return datetime.strptime(date_str.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _is_date_expired(date_str):
    """Return True if the date string represents a date in the past."""
    parsed = _parse_date(date_str)
    if parsed is None:
        return None  # Unknown
    return parsed < date.today()


class DocumentQualityChecker:
    """
    Assesses the quality of a document image before OCR processing.
    Returns a quality score and a list of issues detected.
    """

    # Minimum dimensions we expect for a readable document
    MIN_WIDTH = 400
    MIN_HEIGHT = 250

    @staticmethod
    def assess(image):
        """
        Assess image quality for OCR.

        Args:
            image: PIL.Image instance

        Returns:
            dict: {
                'score': float (0.0 – 1.0),
                'issues': list[str],
                'is_acceptable': bool,
            }
        """
        issues = []
        score = 1.0

        # 1. Resolution check
        width, height = image.size
        if width < DocumentQualityChecker.MIN_WIDTH or height < DocumentQualityChecker.MIN_HEIGHT:
            issues.append(
                f"Image too small ({width}×{height}px). Minimum: {DocumentQualityChecker.MIN_WIDTH}×{DocumentQualityChecker.MIN_HEIGHT}px."
            )
            score -= 0.4

        # 2. Brightness check (convert to greyscale, check mean)
        try:
            grey = image.convert("L")
            pixels = list(grey.getdata())
            mean_brightness = sum(pixels) / len(pixels)
            if mean_brightness < 50:
                issues.append("Image is too dark.")
                score -= 0.3
            elif mean_brightness > 230:
                issues.append("Image is overexposed / too bright.")
                score -= 0.2
        except Exception:
            pass

        # 3. Blur detection using variance of the Laplacian approximation
        try:
            grey = image.convert("L")
            laplacian = grey.filter(ImageFilter.FIND_EDGES)
            lap_pixels = list(laplacian.getdata())
            mean_lap = sum(lap_pixels) / len(lap_pixels)
            variance = sum((p - mean_lap) ** 2 for p in lap_pixels) / len(lap_pixels)
            if variance < 100:
                issues.append("Image appears blurry. Please retake with better focus.")
                score -= 0.3
        except Exception:
            pass

        score = max(0.0, min(1.0, score))
        return {
            "score": round(score, 2),
            "issues": issues,
            "is_acceptable": score >= 0.5,
        }


class DocumentClassifier:
    """
    Classifies a document as one of the known document types based on
    keyword signals in the extracted OCR text.
    """

    SIGNALS = {
        "kenya_id": ["REPUBLIC OF KENYA", "NATIONAL IDENTITY CARD", "JAMHURI YA KENYA"],
        "uganda_id": ["REPUBLIC OF UGANDA", "NATIONAL IDENTIFICATION", "UGANDA NIN"],
        "tanzania_id": ["JAMHURI YA MUUNGANO WA TANZANIA", "KITAMBULISHO CHA TAIFA", "NIDA"],
        "passport": ["PASSPORT", "PASSEPORT", "P<", "REPUBLIC", "NATIONALITY"],
        "drivers_license": ["DRIVING LICENCE", "DRIVER LICENSE", "DRIVING LICENSE", "NTSA", "DVLA"],
        "business_registration": [
            "CERTIFICATE OF INCORPORATION",
            "BUSINESS REGISTRATION",
            "REGISTRAR OF COMPANIES",
        ],
    }

    @staticmethod
    def classify(text):
        """
        Return the best-guess document type and confidence.

        Returns:
            tuple: (document_type: str, confidence: float)
        """
        text_upper = text.upper()
        scores = {}
        for doc_type, keywords in DocumentClassifier.SIGNALS.items():
            hits = sum(1 for kw in keywords if kw in text_upper)
            scores[doc_type] = hits / len(keywords) if keywords else 0

        if not scores or max(scores.values()) == 0:
            return "unknown", 0.0

        best_type = max(scores, key=scores.get)
        return best_type, round(scores[best_type], 2)


class OCRService:
    """
    Service for Optical Character Recognition (OCR) on KYC documents.

    Enhancements in this version:
    - Document image quality pre-assessment
    - Document type auto-classification
    - Country-specific field extraction (Kenya ID, Uganda ID, Tanzania ID, Passport, DL)
    - Expiry date extraction and validation
    - Improved date-of-birth parsing
    - Enhanced confidence scoring
    """

    @staticmethod
    def preprocess_image(image):
        """Apply basic preprocessing to improve OCR accuracy."""
        # Convert to RGB if needed
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        # Slight sharpening
        image = image.filter(ImageFilter.SHARPEN)
        # Contrast boost
        image = ImageEnhance.Contrast(image).enhance(1.5)
        return image

    @staticmethod
    def extract_text(file_path):
        """
        Extract text from an image or PDF file.
        Applies preprocessing for improved OCR accuracy.
        """
        try:
            text = ""
            if file_path.lower().endswith(".pdf"):
                try:
                    images = convert_from_path(file_path, dpi=200)
                    for image in images:
                        image = OCRService.preprocess_image(image)
                        text += pytesseract.image_to_string(image, config="--psm 6") + "\n"
                except Exception as e:
                    logger.error(f"Error converting PDF for OCR: {str(e)}")
                    return ""
            else:
                with Image.open(file_path) as img:
                    img = OCRService.preprocess_image(img)
                    text = pytesseract.image_to_string(img, config="--psm 6")

            return text.strip()
        except Exception as e:
            logger.error(f"OCR extraction failed for {file_path}: {str(e)}")
            return ""

    @staticmethod
    def assess_image_quality(file_path):
        """
        Assess document image quality before processing.

        Returns:
            dict: Quality assessment result from DocumentQualityChecker
        """
        try:
            if file_path.lower().endswith(".pdf"):
                images = convert_from_path(file_path, dpi=150, first_page=1, last_page=1)
                if not images:
                    return {"score": 0.0, "issues": ["Could not read PDF."], "is_acceptable": False}
                image = images[0]
            else:
                image = Image.open(file_path)

            return DocumentQualityChecker.assess(image)
        except Exception as e:
            logger.error(f"Quality assessment failed for {file_path}: {str(e)}")
            return {"score": 0.0, "issues": [str(e)], "is_acceptable": False}

    @staticmethod
    def classify_document(text):
        """
        Auto-classify document type from OCR text.

        Returns:
            tuple: (document_type, confidence)
        """
        return DocumentClassifier.classify(text)

    @staticmethod
    def parse_kenya_id(text):
        """Extract fields specific to Kenya National Identity Card."""
        data = {}
        for field, pattern in KENYA_ID_PATTERNS.items():
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                data[field] = match.group(1) if match.lastindex else match.group(0)

        # Validate expiry: Kenya IDs don't expire, so skip expiry check
        data["_document_type"] = "kenya_id"
        return data

    @staticmethod
    def parse_passport(text):
        """Extract fields from a passport, including MRZ if present."""
        data = {}
        for field, pattern in PASSPORT_MRZ_PATTERNS.items():
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                data[field] = match.group(1) if match.lastindex else match.group(0)

        # Parse MRZ line 2 for structured data
        mrz2_match = re.search(PASSPORT_MRZ_PATTERNS["mrz_line2"], text)
        if mrz2_match:
            mrz2 = mrz2_match.group(0)
            data["mrz_passport_number"] = mrz2[:9].replace("<", "")
            # DOB from MRZ (YYMMDD at positions 13-18)
            if len(mrz2) >= 19:
                mrz2[13:19]
                try:
                    year = int(mrz2[13:15])
                    # Assume 2000s for year < 30, else 1900s
                    year += 2000 if year < 30 else 1900
                    data["mrz_date_of_birth"] = f"{mrz2[15:17]}/{mrz2[17:19]}/{year}"
                except ValueError:
                    pass
            # Expiry from MRZ (positions 21-26)
            if len(mrz2) >= 27:
                mrz_exp = mrz2[21:27]
                try:
                    year = int(mrz_exp[:2])
                    year += 2000 if year < 50 else 1900
                    data["mrz_expiry_date"] = f"{mrz_exp[4:6]}/{mrz_exp[2:4]}/{year}"
                except ValueError:
                    pass
            data["mrz_sex"] = mrz2[20] if len(mrz2) > 20 else ""

        data["_document_type"] = "passport"

        # Check expiry
        expiry_str = data.get("mrz_expiry_date") or data.get("expiry_date")
        if expiry_str:
            expired = _is_date_expired(expiry_str)
            if expired is True:
                data["_expired"] = True
                logger.warning(f"Passport appears expired (expiry: {expiry_str})")
            elif expired is False:
                data["_expired"] = False

        return data

    @staticmethod
    def parse_drivers_license(text):
        """Extract fields from a driving licence."""
        data = {}
        for field, pattern in DRIVERS_LICENSE_PATTERNS.items():
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                data[field] = match.group(1) if match.lastindex else match.group(0)

        data["_document_type"] = "drivers_license"

        expiry_str = data.get("expiry_date")
        if expiry_str:
            expired = _is_date_expired(expiry_str)
            if expired is True:
                data["_expired"] = True
                logger.warning(f"Driving licence appears expired (expiry: {expiry_str})")
            elif expired is False:
                data["_expired"] = False

        return data

    @staticmethod
    def parse_id_card(text):
        """
        Auto-detect document type and extract relevant fields.
        Falls back to generic extraction if no specific type is detected.
        """
        doc_type, confidence = DocumentClassifier.classify(text)
        logger.info(f"Document classified as '{doc_type}' with confidence {confidence}")

        if doc_type == "kenya_id":
            return OCRService.parse_kenya_id(text)
        elif doc_type == "passport":
            return OCRService.parse_passport(text)
        elif doc_type == "drivers_license":
            return OCRService.parse_drivers_license(text)
        elif doc_type == "uganda_id":
            data = {}
            for field, pattern in UGANDA_ID_PATTERNS.items():
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    data[field] = match.group(1) if match.lastindex else match.group(0)
            data["_document_type"] = "uganda_id"
            return data
        elif doc_type == "tanzania_id":
            data = {}
            for field, pattern in TANZANIA_ID_PATTERNS.items():
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    data[field] = match.group(1) if match.lastindex else match.group(0)
            data["_document_type"] = "tanzania_id"
            return data
        else:
            # Generic fallback
            data = {}
            id_match = re.search(r"\b\d{7,10}\b", text)
            if id_match:
                data["document_number"] = id_match.group(0)
            dob_match = re.search(r"\b\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}\b", text)
            if dob_match:
                data["date_of_birth"] = dob_match.group(0)
            data["_document_type"] = "unknown"
            return data

    @staticmethod
    def compare_data(extracted_text, user_profile, user_provided_data=None):
        """
        Compare extracted text with user profile and user-provided data.
        Returns a confidence score (0.0 - 1.0).

        Args:
            extracted_text: Text extracted from document via OCR
            user_profile: User's profile object
            user_provided_data: Dictionary of fields user provided in the form

        Returns:
            float: Match score between 0.0 and 1.0
        """
        if not extracted_text:
            return 0.0

        score = 0.0
        checks = 0
        match_details = {}

        # Check Name Match against profile
        full_name = f"{user_profile.user.first_name} {user_profile.user.last_name}".strip()

        if full_name:
            name_ratio = fuzz.partial_token_set_ratio(full_name.lower(), extracted_text.lower())
            match_score = name_ratio / 100.0
            score += match_score
            checks += 1
            match_details["profile_name"] = match_score

        # Compare user-provided data against extracted text
        if user_provided_data and isinstance(user_provided_data, dict):
            extracted_fields = user_provided_data.get("extracted_fields", {})

            for field_name, field_value in extracted_fields.items():
                if field_value and isinstance(field_value, str) and len(field_value) > 2:
                    field_ratio = fuzz.partial_token_set_ratio(
                        field_value.lower(), extracted_text.lower()
                    )
                    field_match = field_ratio / 100.0

                    weight = 1.0
                    if field_name in [
                        "id_number",
                        "passport_number",
                        "license_number",
                        "registration_number",
                        "tax_id_number",
                        "account_number",
                    ]:
                        weight = 1.5
                    elif field_name in [
                        "full_name",
                        "surname",
                        "given_names",
                        "company_name",
                        "taxpayer_name",
                        "account_holder_name",
                    ]:
                        weight = 1.3

                    score += field_match * weight
                    checks += weight
                    match_details[field_name] = field_match

        final_score = score / checks if checks > 0 else 0.0

        logger.info(f"OCR Match Details: {match_details}, Final Score: {final_score}")

        return final_score

    @staticmethod
    def compare_document_fields(document):
        """
        Compare a KYC document's user-provided data against OCR-extracted text.

        Args:
            document: KYCDocument instance

        Returns:
            tuple: (match_score, match_details)
        """
        if not document.document_file:
            return 0.0, {}

        try:
            extracted_text = OCRService.extract_text(document.document_file.path)

            if not extracted_text:
                return 0.0, {"error": "Could not extract text from document"}

            user_provided = document.ocr_data
            match_details = {"extracted_text_length": len(extracted_text), "field_matches": {}}

            if not user_provided or not user_provided.get("extracted_fields"):
                return 0.0, {"error": "No user-provided data to compare"}

            score = 0.0
            checks = 0

            for field_name, field_value in user_provided.get("extracted_fields", {}).items():
                if field_value and isinstance(field_value, str) and len(field_value) > 2:
                    field_ratio = fuzz.partial_token_set_ratio(
                        str(field_value).lower(), extracted_text.lower()
                    )
                    field_match = field_ratio / 100.0

                    match_details["field_matches"][field_name] = {
                        "provided": field_value,
                        "match_score": field_match,
                        "found_in_document": field_match > 0.7,
                    }

                    score += field_match
                    checks += 1

            final_score = score / checks if checks > 0 else 0.0
            match_details["overall_score"] = final_score

            return final_score, match_details

        except Exception as e:
            logger.error(f"Document field comparison failed: {str(e)}")
            return 0.0, {"error": str(e)}

    @staticmethod
    def full_analysis(file_path, user_profile=None, user_provided_data=None):
        """
        Run the complete OCR analysis pipeline on a document file:
          1. Image quality assessment
          2. Text extraction
          3. Document classification
          4. Field extraction (country-specific)
          5. Data comparison / confidence scoring

        Returns:
            dict with keys: quality, doc_type, confidence, fields, match_score, extracted_text
        """
        result = {
            "quality": None,
            "doc_type": "unknown",
            "doc_type_confidence": 0.0,
            "fields": {},
            "match_score": 0.0,
            "extracted_text": "",
            "expired": None,
        }

        # Step 1: Quality check
        quality = OCRService.assess_image_quality(file_path)
        result["quality"] = quality
        if not quality["is_acceptable"]:
            logger.warning(f"Document quality too low for {file_path}: {quality['issues']}")

        # Step 2: Text extraction
        text = OCRService.extract_text(file_path)
        result["extracted_text"] = text

        if not text:
            return result

        # Step 3: Classify
        doc_type, doc_confidence = OCRService.classify_document(text)
        result["doc_type"] = doc_type
        result["doc_type_confidence"] = doc_confidence

        # Step 4: Field extraction
        fields = OCRService.parse_id_card(text)
        result["fields"] = fields
        result["expired"] = fields.get("_expired")

        # Step 5: Match score
        if user_profile:
            result["match_score"] = OCRService.compare_data(text, user_profile, user_provided_data)

        return result
