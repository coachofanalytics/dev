import os
import sys

import django

# Setup Django environment
sys.path.append(os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.template import TemplateSyntaxError  # noqa: E402
from django.template.loader import get_template  # noqa: E402


def debug_template(template_path):
    print(f"\n>>> Checking template: {template_path}")
    try:
        get_template(template_path)
        print(f"SUCCESS: {template_path} loaded fine.")
    except TemplateSyntaxError as e:
        print(f"SYNTAX ERROR in {template_path}:")
        print(f"Message: {e}")
    except Exception as e:
        print(f"OTHER ERROR in {template_path}:")
        print(type(e).__name__, ":", e)


if __name__ == "__main__":
    templates = [
        "marketplace/business_detail.html",
        "accounts/profile.html",
    ]
    for t in templates:
        debug_template(t)
