from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from accounts.models import PaymentInformation, PaymentPlan, PaymentSubplan


class PaymentPlanTest(TestCase):
    def test_create_payment_plan(self):
        plan = PaymentPlan.objects.create(name="Monthly Plan")
        self.assertIsNotNone(plan.pk)
        self.assertEqual(PaymentPlan.objects.get(pk=plan.pk).name, "Monthly Plan")

    def test_payment_plan_string(self):
        plan = PaymentPlan(name="Monthly Plan")
        self.assertEqual(str(plan), "Monthly Plan")

    def test_update_payment_plan(self):
        plan = PaymentPlan.objects.create(name="Monthly Plan")
        plan.name = "Annual Plan"
        plan.save()
        plan.refresh_from_db()
        self.assertEqual(plan.name, "Annual Plan")

    def test_delete_payment_plan(self):
        plan = PaymentPlan.objects.create(name="Monthly Plan")
        plan_id = plan.pk
        plan.delete()
        self.assertFalse(PaymentPlan.objects.filter(pk=plan_id).exists())


class PaymentSubplanTest(TestCase):
    def setUp(self):
        self.plan = PaymentPlan.objects.create(name="Monthly Plan")
        self.subplan = PaymentSubplan.objects.create(
            plan=self.plan, name="Three Months"
        )

    def test_create_subplan(self):
        self.assertIsNotNone(self.subplan.pk)
        self.assertEqual(
            PaymentSubplan.objects.get(pk=self.subplan.pk).name, "Three Months"
        )

    def test_subplan_relationship(self):
        self.subplan.refresh_from_db()
        self.assertEqual(self.subplan.plan, self.plan)
        self.assertIn(self.subplan, self.plan.subplans.all())

    def test_subplan_string(self):
        self.assertEqual(str(self.subplan), "Monthly Plan / Three Months")

    def test_protected_payment_plan(self):
        with self.assertRaises(ProtectedError):
            self.plan.delete()
        self.assertTrue(PaymentPlan.objects.filter(pk=self.plan.pk).exists())


class PaymentInformationTest(TestCase):
    def setUp(self):
        self.plan = PaymentPlan.objects.create(name="Monthly Plan")
        self.other_plan = PaymentPlan.objects.create(name="Annual Plan")
        self.subplan = PaymentSubplan.objects.create(
            plan=self.plan, name="Three Months"
        )

    def test_valid_plan_and_subplan(self):
        payment = PaymentInformation(plan=self.plan, subplan=self.subplan)
        payment.clean()

    def test_invalid_plan_and_subplan(self):
        payment = PaymentInformation(plan=self.other_plan, subplan=self.subplan)
        with self.assertRaises(ValidationError) as error:
            payment.clean()
        self.assertIn("subplan", error.exception.message_dict)

    def test_optional_subplan(self):
        payment = PaymentInformation(plan=self.plan, subplan=None)
        payment.clean()
        field = PaymentInformation._meta.get_field("subplan")
        self.assertTrue(field.null)
        self.assertTrue(field.blank)

    def test_negative_payment_amounts(self):
        fields = (
            "service_fee", "down_payment", "student_discount", "remaining_balance"
        )
        for name in fields:
            with self.subTest(field=name):
                field = PaymentInformation._meta.get_field(name)
                with self.assertRaises(ValidationError):
                    field.clean(Decimal("-100.00"), PaymentInformation())

    def test_valid_payment_amount(self):
        field = PaymentInformation._meta.get_field("service_fee")
        amount = field.clean(Decimal("5000.00"), PaymentInformation())
        self.assertEqual(amount, Decimal("5000.00"))
