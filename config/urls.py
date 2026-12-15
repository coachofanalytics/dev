"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import views as auth_views
from django.http import HttpResponse
from django.urls import include, path
from django.views.generic import RedirectView, TemplateView
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from accounts import views as accounts_views
from accounts.password_reset_views import SecurePasswordResetView
from core.media import uploaded_file
from gdpr import views as gdpr_views


# Google Search Console verification
def google_verification(request):
    return HttpResponse(
        "google-site-verification: google36b2ead87d1393f1.html", content_type="text/html"
    )


urlpatterns = [
    path("admin/", admin.site.urls),
    # Uploaded files, with an access check
    path("media/<path:path>", uploaded_file, name="uploaded_file"),
    # Landing page and core URLs
    path("", include("core.urls")),
    # Alias for 'home' - redirects to landing page for backwards compatibility
    path("home/", RedirectView.as_view(pattern_name="core:landing", permanent=False), name="home"),
    # Google Search Console verification
    path("google36b2ead87d1393f1.html", google_verification, name="google_verification"),
    # SEO Files
    path(
        "robots.txt",
        TemplateView.as_view(template_name="robots.txt", content_type="text/plain"),
        name="robots_txt",
    ),
    path(
        "sitemap.xml",
        TemplateView.as_view(template_name="sitemap.xml", content_type="application/xml"),
        name="sitemap_xml",
    ),
    # Authentication URLs
    # Redirect old register URL to new onboarding flow
    path(
        "register/",
        RedirectView.as_view(pattern_name="onboarding:register", permanent=True),
        name="register",
    ),
    path("login/", accounts_views.CustomLoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(next_page="login"), name="logout"),
    # Profile and Dashboard URLs
    path("profile/", accounts_views.profile, name="my_profile"),
    path("edit-profile/", accounts_views.edit_profile, name="edit_profile"),
    path(
        "settings/confirm-email/<str:token>/",
        accounts_views.confirm_email_change,
        name="confirm_email_change",
    ),
    path("settings/my-data/", gdpr_views.my_data, name="my_data"),
    path("settings/my-data/download/", gdpr_views.download_my_data, name="download_my_data"),
    path("settings/my-data/delete/", gdpr_views.request_deletion, name="request_deletion"),
    path("settings/my-data/keep/", gdpr_views.cancel_deletion, name="cancel_deletion"),
    path("settings/", accounts_views.user_settings, name="settings"),
    path("profile/<str:username>/", accounts_views.profile, name="profile"),
    path("dashboard/", accounts_views.dashboard_redirect, name="dashboard"),
    path("dashboard/investor/", accounts_views.investor_dashboard, name="investor_dashboard"),
    path(
        "dashboard/investor/preferences/",
        accounts_views.investment_preferences,
        name="investment_preferences",
    ),
    path("dashboard/business/", accounts_views.business_dashboard, name="business_dashboard"),
    path("dashboard/individual/", accounts_views.individual_dashboard, name="individual_dashboard"),
    # Staff Dashboard URLs
    path("staff/dashboard/", accounts_views.staff_dashboard, name="staff_dashboard"),
    path("staff/users/", accounts_views.staff_users_list, name="staff_users_list"),
    path("staff/categories/", accounts_views.staff_categories_list, name="staff_categories_list"),
    # Social Authentication URLs
    path("oauth/", include("social_django.urls", namespace="social")),
    # Email verification URLs (django-allauth)
    # Our own pages check the terms, the security question, two factor codes and the email rule
    path("accounts/signup/", RedirectView.as_view(pattern_name="onboarding:register")),
    path("accounts/login/", RedirectView.as_view(pattern_name="login", query_string=True)),
    path("accounts/", include("allauth.urls")),
    # Legal Pages
    path(
        "policy/", TemplateView.as_view(template_name="privacy_policy.html"), name="privacy_policy"
    ),
    path(
        "terms/",
        TemplateView.as_view(template_name="terms_of_service.html"),
        name="terms_of_service",
    ),
    # Payment and Wallet URLs
    path("payments/", include("payments.urls")),
    # Marketplace URLs
    path("marketplace/", include("marketplace.urls")),
    # MFA URLs
    path("mfa/", include("accounts.mfa.urls", namespace="mfa")),
    # Audit URLs
    path("audit/", include("audit.urls", namespace="audit")),
    # KYC URLs
    path("kyc/", include("kyc.urls", namespace="kyc")),
    # Onboarding URLs
    path("onboarding/", include("onboarding.urls", namespace="onboarding")),
    # Messaging URLs
    path("messages/", include("messaging.urls", namespace="messaging")),
    # Password Management URLs
    path(
        "password-change/",
        auth_views.PasswordChangeView.as_view(
            template_name="registration/password_change_form.html",
            success_url="/password-change/done/",
        ),
        name="password_change",
    ),
    path(
        "password-change/done/",
        auth_views.PasswordChangeDoneView.as_view(
            template_name="registration/password_change_done.html"
        ),
        name="password_change_done",
    ),
    path(
        "password-reset/",
        SecurePasswordResetView.as_view(template_name="registration/password_reset_form.html"),
        name="password_reset",
    ),
    path(
        "password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="registration/password_reset_done.html"
        ),
        name="password_reset_done",
    ),
    path(
        "password-reset-confirm/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html"
        ),
        name="password_reset_confirm",
    ),
    path(
        "password-reset-complete/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html"
        ),
        name="password_reset_complete",
    ),
    # ============================================================================
    # API VERSIONING (v1)
    # ============================================================================
    # Versioned API endpoints - future breaking changes go to /api/v2/
    # These mirror the existing app URLs with a version prefix for API stability
    path("api/v1/payments/", include(("payments.urls", "payments"), namespace="api_v1_payments")),
    path(
        "api/v1/marketplace/",
        include(("marketplace.urls", "marketplace"), namespace="api_v1_marketplace"),
    ),
    path("api/v1/kyc/", include(("kyc.urls", "kyc"), namespace="api_v1_kyc")),
    path("api/v1/audit/", include(("audit.urls", "audit"), namespace="api_v1_audit")),
    # ============================================================================
    # API DOCUMENTATION (OpenAPI / Swagger)
    # ============================================================================
    path("api/schema/", staff_member_required(SpectacularAPIView.as_view()), name="schema"),
    path(
        "api/docs/",
        staff_member_required(SpectacularSwaggerView.as_view(url_name="schema")),
        name="swagger-ui",
    ),
    path(
        "api/redoc/",
        staff_member_required(SpectacularRedocView.as_view(url_name="schema")),
        name="redoc",
    ),
]

# Custom error handlers
handler400 = "core.views.bad_request"
handler403 = "core.views.permission_denied"
handler404 = "core.views.page_not_found"
handler500 = "core.views.server_error"

# Serve static files in development
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
