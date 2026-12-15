"""
Script to create test users for Biashara Bridges
Run with: python manage.py runscript create_test_users
Or via shell: exec(open('scripts/create_test_users.py').read())
"""

import os

import django

# Setup Django if needed
if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()

from django.contrib.auth.models import User

from accounts.models import Category, Role, Staff

# Password for all test users
DEFAULT_PASSWORD = "TestPass123!"


def create_test_users():
    # Get categories
    individual_cat = Category.objects.get(slug="individual")
    business_cat = Category.objects.get(slug="business")
    investor_cat = Category.objects.get(slug="investor")

    # Create or get a Staff role
    staff_role, _ = Role.objects.get_or_create(
        name="Staff Member",
        defaults={
            "description": "Regular staff member",
            "can_manage_users": False,
            "can_manage_categories": False,
            "can_manage_staff": False,
            "can_view_reports": True,
            "can_moderate_content": True,
            "can_view_executive_dashboard": False,
        },
    )

    executive_role, _ = Role.objects.get_or_create(
        name="Executive",
        defaults={
            "description": "Executive staff with full access",
            "can_manage_users": True,
            "can_manage_categories": True,
            "can_manage_staff": True,
            "can_view_reports": True,
            "can_moderate_content": True,
            "can_view_executive_dashboard": True,
        },
    )

    created_users = []

    # Create Individual Users
    for i in range(1, 4):
        username = f"individual{i}"
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": f"individual{i}@test.com",
                "first_name": "Individual",
                "last_name": f"User{i}",
            },
        )
        if created:
            user.set_password(DEFAULT_PASSWORD)
            user.save()
        user.profile.category = individual_cat
        user.profile.save()
        created_users.append(("Individual", username, DEFAULT_PASSWORD))

    # Create Business Users
    for i in range(1, 4):
        username = f"business{i}"
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": f"business{i}@test.com",
                "first_name": "Business",
                "last_name": f"Owner{i}",
            },
        )
        if created:
            user.set_password(DEFAULT_PASSWORD)
            user.save()
        user.profile.category = business_cat
        user.profile.company_name = f"Test Business {i} Ltd"
        user.profile.save()
        created_users.append(("Business", username, DEFAULT_PASSWORD))

    # Create Investor Users
    for i in range(1, 4):
        username = f"investor{i}"
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": f"investor{i}@test.com",
                "first_name": "Investor",
                "last_name": f"Person{i}",
            },
        )
        if created:
            user.set_password(DEFAULT_PASSWORD)
            user.save()
        user.profile.category = investor_cat
        user.profile.save()
        created_users.append(("Investor", username, DEFAULT_PASSWORD))

    # Create Staff Users
    for i in range(1, 4):
        username = f"staff{i}"
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": f"staff{i}@test.com",
                "first_name": "Staff",
                "last_name": f"Member{i}",
                "is_staff": True,
            },
        )
        if created:
            user.set_password(DEFAULT_PASSWORD)
            user.save()

        # Create Staff profile
        Staff.objects.get_or_create(
            user=user,
            defaults={
                "role": staff_role,
                "employee_id": f"EMP00{i}",
                "department": "Operations",
                "is_active": True,
            },
        )
        created_users.append(("Staff", username, DEFAULT_PASSWORD))

    # Create Staff Executive Users
    for i in range(1, 4):
        username = f"executive{i}"
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": f"executive{i}@test.com",
                "first_name": "Executive",
                "last_name": f"Leader{i}",
                "is_staff": True,
            },
        )
        if created:
            user.set_password(DEFAULT_PASSWORD)
            user.save()

        # Create Staff profile with executive role
        Staff.objects.get_or_create(
            user=user,
            defaults={
                "role": executive_role,
                "employee_id": f"EXE00{i}",
                "department": "Management",
                "is_active": True,
            },
        )
        created_users.append(("Staff Executive", username, DEFAULT_PASSWORD))

    return created_users


if __name__ == "__main__":
    users = create_test_users()
    print("\n=== TEST USERS CREATED ===\n")
    print(f"{'Role':<20} {'Username':<15} {'Password':<15}")
    print("-" * 50)
    for role, username, password in users:
        print(f"{role:<20} {username:<15} {password:<15}")
    print("\n")
