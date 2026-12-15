"""
Management command to reset Stripe payment gateway configuration with proper encryption.
"""

from django.conf import settings
from django.core.management.base import BaseCommand

from payments.models import PaymentGatewayConfig


class Command(BaseCommand):
    help = "Reset Stripe payment gateway configuration with proper encryption"

    def handle(self, *args, **options):
        self.stdout.write("Resetting Stripe payment gateway configuration...")

        try:
            # Delete existing Stripe config (if corrupted)
            PaymentGatewayConfig.objects.filter(gateway_name="stripe").delete()
            self.stdout.write(self.style.SUCCESS("Deleted existing Stripe configuration"))

            # Create new Stripe configuration with proper encryption
            stripe_config = PaymentGatewayConfig.objects.create(
                gateway_name="stripe",
                is_active=True,
                is_test_mode=False,  # Using live keys
            )

            # Set configuration data (this will automatically encrypt it)
            stripe_config.config_data = {
                "secret_key": settings.STRIPE_SECRET_KEY,
                "publishable_key": settings.STRIPE_PUBLIC_KEY,
                "webhook_secret": settings.STRIPE_WEBHOOK_SECRET,
            }
            stripe_config.save()

            self.stdout.write(
                self.style.SUCCESS(f"Successfully created Stripe configuration: {stripe_config}")
            )

            # Verify it can be decrypted
            test_config = stripe_config.config_data
            if test_config.get("secret_key"):
                self.stdout.write(
                    self.style.SUCCESS("Configuration verified - decryption working correctly")
                )
            else:
                self.stdout.write(
                    self.style.ERROR("Warning: Configuration created but verification failed")
                )

        except Exception as e:
            self.stdout.write(self.style.ERROR(f"Error: {e}"))
            raise
