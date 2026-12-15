"""
Data migration to seed default categories.
"""
from django.db import migrations


def seed_categories(apps, schema_editor):
    Category = apps.get_model('accounts', 'Category')

    categories = [
        {
            'name': 'Individual',
            'slug': 'individual',
            'description': 'Individual investors and professionals',
            'is_active': True,
        },
        {
            'name': 'Business',
            'slug': 'business',
            'description': 'Business owners and entrepreneurs',
            'is_active': True,
        },
        {
            'name': 'Investor',
            'slug': 'investor',
            'description': 'Investors looking for opportunities',
            'is_active': True,
        },
        {
            'name': 'Diaspora',
            'slug': 'diaspora',
            'description': 'Kenyan diaspora members',
            'is_active': True,
        },
        {
            'name': 'Government',
            'slug': 'government',
            'description': 'Government officials and agencies',
            'is_active': True,
        },
        {
            'name': 'Partner',
            'slug': 'partner',
            'description': 'Strategic partners and organizations',
            'is_active': True,
        },
    ]

    for cat_data in categories:
        Category.objects.get_or_create(
            slug=cat_data['slug'],
            defaults=cat_data
        )


def reverse_categories(apps, schema_editor):
    # Don't delete categories on reverse - they may have users
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_update_site_domain'),
    ]

    operations = [
        migrations.RunPython(seed_categories, reverse_categories),
    ]
