from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import User

from .models import Category, Role, Staff, UserProfile
from .permissions import user_is_staff_member
from .shared_email import TAKEN, account_type, email_is_taken


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "is_active", "created_at"]
    list_filter = ["is_active", "created_at"]
    search_fields = ["name", "slug", "description"]
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ["created_at", "updated_at"]


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "can_manage_users",
        "can_manage_categories",
        "can_manage_staff",
        "can_moderate_content",
        "can_view_executive_dashboard",
    ]
    list_filter = [
        "can_manage_users",
        "can_manage_categories",
        "can_manage_staff",
        "can_view_executive_dashboard",
    ]
    search_fields = ["name", "description"]
    readonly_fields = ["created_at", "updated_at"]

    fieldsets = (
        ("Basic Information", {"fields": ("name", "description")}),
        (
            "Permissions",
            {
                "fields": (
                    "can_manage_users",
                    "can_manage_categories",
                    "can_manage_staff",
                    "can_view_reports",
                    "can_moderate_content",
                    "can_view_executive_dashboard",
                )
            },
        ),
        ("Timestamps", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )


@admin.register(Staff)
class StaffAdmin(admin.ModelAdmin):
    list_display = ["user", "employee_id", "role", "department", "is_active", "hired_date"]
    list_filter = ["is_active", "role", "department", "hired_date"]
    search_fields = ["user__username", "user__email", "employee_id", "department"]
    readonly_fields = ["created_at", "updated_at"]

    fieldsets = (
        ("User Information", {"fields": ("user", "employee_id", "role")}),
        ("Employment Details", {"fields": ("department", "hired_date", "is_active")}),
        ("Notes", {"fields": ("notes",)}),
        ("Timestamps", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )


class MemberProfileForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        user, category = data.get("user"), data.get("category")
        if user and category and not user_is_staff_member(user):
            if email_is_taken(user.email, category.slug, user):
                self.add_error("category", TAKEN)
        return data


class MemberForm(UserChangeForm):
    def clean_email(self):
        email = self.cleaned_data["email"]
        if email.lower() != (self.instance.email or "").lower():
            if email_is_taken(email, account_type(self.instance), self.instance):
                raise forms.ValidationError(TAKEN)
        return email


admin.site.unregister(User)


@admin.register(User)
class MemberAdmin(UserAdmin):
    form = MemberForm


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    form = MemberProfileForm
    list_display = ["user", "category", "phone", "location", "created_at"]
    list_filter = ["category", "created_at"]
    search_fields = ["user__username", "user__email", "phone", "location"]
    readonly_fields = ["created_at", "updated_at"]

    fieldsets = (
        ("User Information", {"fields": ("user", "category")}),
        ("Profile Details", {"fields": ("bio", "phone", "location", "website")}),
        ("Documents", {"fields": ("document",)}),
        ("Timestamps", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )
