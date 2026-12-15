"""
Grant the executive-dashboard capability to the "Director" role.

The executive dashboard is the Directors/CEOs oversight view; before the
is_staff -> capability cutover (0012/0013) any staff could reach it. 0013
granted the capability to the "Executive" role; this extends it to "Director"
so existing director(s) retain the access they had under the old gate. Regular
"Staff Member" roles stay excluded (the intended fix). Idempotent no-op if no
"Director" role exists.
"""
from django.db import migrations


def grant_director_capability(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    Role.objects.filter(name="Director").update(can_view_executive_dashboard=True)


def revoke_director_capability(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    Role.objects.filter(name="Director").update(can_view_executive_dashboard=False)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0013_grant_executive_dashboard_capability'),
    ]

    operations = [
        migrations.RunPython(grant_director_capability, revoke_director_capability),
    ]
