"""
Data migration to deactivate categories that don't have views.
Only keep: Individual, Business, Investor
"""
from django.db import migrations


def deactivate_categories(apps, schema_editor):
    Category = apps.get_model('accounts', 'Category')

    # Deactivate categories that don't have views
    Category.objects.filter(slug__in=['diaspora', 'government', 'partner']).update(is_active=False)


def reverse_deactivate(apps, schema_editor):
    Category = apps.get_model('accounts', 'Category')

    # Reactivate categories
    Category.objects.filter(slug__in=['diaspora', 'government', 'partner']).update(is_active=True)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0004_seed_categories'),
    ]

    operations = [
        migrations.RunPython(deactivate_categories, reverse_deactivate),
    ]
