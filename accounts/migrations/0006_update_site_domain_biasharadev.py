"""
Data migration to update the Site domain to biasharabridges.com.
"""
from django.db import migrations


def update_site_domain(apps, schema_editor):
    Site = apps.get_model('sites', 'Site')
    try:
        site = Site.objects.get(id=1)
        site.domain = 'biasharabridges.com'
        site.name = 'Biashara Bridges'
        site.save()
    except Site.DoesNotExist:
        Site.objects.create(
            id=1,
            domain='biasharabridges.com',
            name='Biashara Bridges'
        )


def reverse_site_domain(apps, schema_editor):
    Site = apps.get_model('sites', 'Site')
    try:
        site = Site.objects.get(id=1)
        site.domain = 'biasharabridges.com'
        site.name = 'Biashara Bridges'
        site.save()
    except Site.DoesNotExist:
        pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_remove_extra_categories'),
        ('sites', '0002_alter_domain_unique'),
    ]

    operations = [
        migrations.RunPython(update_site_domain, reverse_site_domain),
    ]
