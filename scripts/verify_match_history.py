import os
import sys

import django
from django.conf import settings

if not settings.configured:
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "biashara_bridges.settings")
    try:
        django.setup()
    except Exception as e:
        print(f"Setup warning: {e}")

from django.contrib import admin

from marketplace.models import MatchHistory


def verify():
    print("\nChecking MatchHistory model...")
    # Check fields
    fields = [f.name for f in MatchHistory._meta.get_fields()]
    print(f"Fields: {fields}")

    assert "investor" in fields
    assert "opportunity" in fields
    assert "is_manual_match" in fields
    print("✅ Model fields verified.")

    # Check Admin
    print("\nChecking Admin Registration...")

    if MatchHistory in admin.site._registry:
        print("✅ MatchHistory is registered in Admin.")
    else:
        print("❌ MatchHistory is NOT registered in Admin.")


verify()
