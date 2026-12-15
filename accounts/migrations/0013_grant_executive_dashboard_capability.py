"""
Grant the executive-dashboard capability to the existing "Executive" role.

``can_view_executive_dashboard`` (added in 0012) is the single source of truth
for executive-dashboard access. Existing roles default to False; this grants it
to the "Executive" role so executives retain access after the cutover from the
old ``is_staff``-based gate. Idempotent: a no-op if no "Executive" role exists.
"""
from django.db import migrations


def grant_executive_capability(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    Role.objects.filter(name="Executive").update(can_view_executive_dashboard=True)


def revoke_executive_capability(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    Role.objects.filter(name="Executive").update(can_view_executive_dashboard=False)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0012_role_can_view_executive_dashboard'),
    ]

    operations = [
        migrations.RunPython(grant_executive_capability, revoke_executive_capability),
    ]
