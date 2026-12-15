from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase

from marketplace.models import InvestmentOpportunity
from marketplace.services.bulk_import_service import BulkImportService

User = get_user_model()


class BulkImportTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="biz_bulk", password="password")
        self.factory = RequestFactory()

    def test_csv_import(self):
        print("\n>>> TESTING BULK IMPORT")

        csv_content = b"""title,description,amount_seeking,minimum_investment,equity_percentage,industry,stage
Startup A,Great AI,100000,10000,10,Technology,seed
Startup B,Agri Tech,50000,5000,5,Agriculture,early
"""
        csv_file = SimpleUploadedFile("test.csv", csv_content, content_type="text/csv")

        success, errors, msgs = BulkImportService.process_csv(csv_file, self.user)

        print(f"Success: {success}, Errors: {errors}")
        for m in msgs:
            print(f"Error: {m}")

        self.assertEqual(success, 2)
        self.assertEqual(errors, 0)
        self.assertEqual(InvestmentOpportunity.objects.count(), 2)

        opp1 = InvestmentOpportunity.objects.get(title="Startup A")
        print(f"Verified: {opp1.title} - {opp1.amount_seeking}")

    def test_invalid_csv(self):
        print("\n>>> TESTING INVALID IMPORT")
        csv_content = b"""title,amount_seeking
        Invalid Row (Missing cols),100
        """
        csv_file = SimpleUploadedFile("invalid.csv", csv_content, content_type="text/csv")
        success, errors, msgs = BulkImportService.process_csv(csv_file, self.user)

        print(f"Success: {success}, Errors: {errors}")
        # Expect error due to missing columns
        print(msgs)
        self.assertGreater(errors, 0)
