# from django.contrib import admin
# # from django.contrib.auth.admin import UserAdmin
# from .models import  UserGroups, PaymentHistory,SPaymentInformation

# from django.contrib import admin

# from .models import PaymentInformation
# # Registering CustomerUser with Django's built-in UserAdmin for a clean UI
# # @admin.register(CustomerUser)
# # class CustomUserAdmin(UserAdmin):
# #     # Add your custom fields to the admin display and edit panels
# #     fieldsets = UserAdmin.fieldsets + (
# #         ("Additional Info", {
# #             "fields": (
# #                 "gender", "phone", "address", "city", "state", 
# #                 "zipcode", "country", "category", "sub_category",
# #                 "is_admin", "is_client", "is_applicant", 
# #                 "is_employee_contract_signed", "resume_file"
# #             )
# #         }),
# #     )
# #     list_display = ("username", "email", "first_name", "last_name", "is_staff", "is_client", "is_applicant")
# #     list_filter = ("is_staff", "is_client", "is_applicant", "category", "is_active")

# # Registering the rest of your models normally
# admin.site.register(UserGroups)
# admin.site.register(PaymentHistory)
# # admin.site.register(Tracker)
# # admin.site.register(LoginHistory)

# @admin.register(PaymentInformation)
# class PaymentInformationAdmin(admin.ModelAdmin):
#     list_display = ("id", "customer", "payment_fees", "down_payment", "fee_balance")
#     list_select_related = ("customer",)
#     readonly_fields = ("created_at", "updated_at")


from django.contrib import admin

from .models import (
    PaymentPlan,
    PaymentSubplan,
    PaymentInformation,
)

@admin.register(PaymentPlan)
class PaymentPlanAdmin(admin.ModelAdmin):
    list_display = ("id", "name")

@admin.register(PaymentSubplan)
class PaymentSubplanAdmin(admin.ModelAdmin):
    list_display = ("id", "plan", "name")
    list_select_related = ("plan",)

@admin.register(PaymentInformation)
class PaymentInformationAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "customer",
        "plan",
        "subplan",
        "service_fee",
        "down_payment",
        "student_discount",
        "remaining_balance",
        "payment_method",
        "contract_submission_date",
        "client_signature_reference",
        "client_signed_on",
        "company_representative",
        "representative_signed_on",
        "created_at",
        "updated_at",
    )

    list_select_related = (
        "customer",
        "plan",
        "subplan",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    list_per_page = 25

    def has_delete_permission(self, request, obj=None):
        return False