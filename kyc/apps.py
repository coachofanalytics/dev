from django.apps import AppConfig


class KycConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "kyc"
    verbose_name = "KYC (Know Your Customer)"

    def ready(self):
        """Import signals to register them when app is ready."""
        try:
            import kyc.signals  # noqa: F401
        except ImportError:
            pass
