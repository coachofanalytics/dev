"""
Data migration to update the Site domain to the VPS domain (biasharabridges.com).

The django.contrib.sites Site row drives the absolute URLs in allauth emails
(email verification, password reset). This points it at the live VPS domain.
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
        ('accounts', '0010_alter_userprofile_industry'),
        ('sites', '0002_alter_domain_unique'),
    ]

    operations = [
        migrations.RunPython(update_site_domain, reverse_site_domain),
    ]
