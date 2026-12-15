# Generated migration for PCI DSS compliance - Encrypt payment gateway API keys

from django.db import migrations, models
import json


def encrypt_existing_configs(apps, schema_editor):
    """
    Migrate plaintext API keys to encrypted storage.

    This function encrypts all existing payment gateway configurations
    for PCI DSS compliance.
    """
    PaymentGatewayConfig = apps.get_model('payments', 'PaymentGatewayConfig')

    # Import encryption service (can't use it directly in migration due to app registry)
    from core.encryption.services.encryption_service import EncryptionService

    for config in PaymentGatewayConfig.objects.all():
        if hasattr(config, 'config_data'):
            try:
                # Get the existing config data (should be a dict)
                config_dict = config.config_data

                # Serialize to JSON
                json_data = json.dumps(config_dict)

                # Encrypt the JSON string
                encrypted = EncryptionService.encrypt(json_data)

                # Store in the new encrypted field
                config.config_data_encrypted = encrypted
                config.save(update_fields=['config_data_encrypted'])

                print(f"Encrypted config for gateway: {config.gateway_name}")

            except Exception as e:
                print(f"Error encrypting config for {config.gateway_name}: {e}")
                raise


def decrypt_configs_reverse(apps, schema_editor):
    """
    Reverse migration: Decrypt data back to plaintext.

    WARNING: This should only be used for rollback purposes.
    """
    PaymentGatewayConfig = apps.get_model('payments', 'PaymentGatewayConfig')

    from core.encryption.services.encryption_service import EncryptionService

    for config in PaymentGatewayConfig.objects.all():
        try:
            if config.config_data_encrypted:
                # Decrypt the data
                decrypted = EncryptionService.decrypt(config.config_data_encrypted)

                # Parse JSON
                config_dict = json.loads(decrypted)

                # Store back in config_data
                config.config_data = config_dict
                config.save(update_fields=['config_data'])

                print(f"Decrypted config for gateway: {config.gateway_name}")

        except Exception as e:
            print(f"Error decrypting config for {config.gateway_name}: {e}")
            raise


class Migration(migrations.Migration):

    dependencies = [
        ('payments', '0005_funds_segregation'),
    ]

    operations = [
        # Step 1: Add the new encrypted field (nullable initially)
        migrations.AddField(
            model_name='paymentgatewayconfig',
            name='config_data_encrypted',
            field=models.TextField(
                blank=True,
                default='',
                help_text='Encrypted JSON containing API keys and configuration'
            ),
        ),

        # Step 2: Migrate data from old field to new encrypted field
        migrations.RunPython(
            encrypt_existing_configs,
            decrypt_configs_reverse
        ),

        # Step 3: Remove the old unencrypted field
        migrations.RemoveField(
            model_name='paymentgatewayconfig',
            name='config_data',
        ),
    ]
