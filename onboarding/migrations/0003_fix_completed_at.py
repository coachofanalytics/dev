# Generated manually to fix OnboardingProgress records with missing completed_at

from django.db import migrations
from django.utils import timezone


def fix_completed_at(apps, schema_editor):
    """Set completed_at for records that have profile_completed=True but no completed_at."""
    OnboardingProgress = apps.get_model('onboarding', 'OnboardingProgress')
    # Fix all records with missing completed_at where profile is marked complete
    count = OnboardingProgress.objects.filter(
        completed_at__isnull=True,
        profile_completed=True
    ).update(completed_at=timezone.now())
    print(f"Fixed {count} OnboardingProgress records with missing completed_at")


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('onboarding', '0002_add_category_selected'),
    ]

    operations = [
        migrations.RunPython(fix_completed_at, noop),
    ]
