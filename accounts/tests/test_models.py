
from django.test import SimpleTestCase

from accounts.models import (
    CustomerUser,
    PaymentPlan,
    PaymentSubplan,
    PaymentInformation,
)


class PaymentSubplanTest(SimpleTestCase):

    def test_subplan_name(self):
        subplan = PaymentSubplan(name="Monthly Payment")
        self.assertEqual(subplan.name, "Monthly Payment")

    def test_payment_plan_relationship(self):
        field = PaymentSubplan._meta.get_field("plan")
        self.assertEqual(field.related_model, PaymentPlan)


class PaymentInformationTest(SimpleTestCase):

    def test_customer_relationship(self):
        field = PaymentInformation._meta.get_field("customer")
        self.assertEqual(field.related_model, CustomerUser)

    def test_plan_relationship(self):
        field = PaymentInformation._meta.get_field("plan")
        self.assertEqual(field.related_model, PaymentPlan)

    def test_subplan_relationship(self):
        field = PaymentInformation._meta.get_field("subplan")
        self.assertEqual(field.related_model, PaymentSubplan)

