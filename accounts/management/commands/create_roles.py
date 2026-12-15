"""
Create the staff roles on a new installation. Roles that exist are left as they are.

Usage: python manage.py create_roles
"""

from django.core.management.base import BaseCommand

from accounts.models import Role

MANAGER = {
    "can_manage_users": True,
    "can_manage_categories": True,
    "can_manage_staff": True,
    "can_view_reports": True,
    "can_moderate_content": True,
    "can_view_executive_dashboard": True,
}
ROLES = {
    "Staff Member": {"can_view_reports": True, "can_moderate_content": True},
    "Executive": MANAGER,
    "Director": MANAGER,
}


class Command(BaseCommand):
    help = "Create the Staff Member, Executive and Director roles if they are missing"

    def handle(self, *args, **options):
        for name, permissions in ROLES.items():
            _, created = Role.objects.get_or_create(name=name, defaults=permissions)
            self.stdout.write(f"{name}: {'created' if created else 'already there'}")
