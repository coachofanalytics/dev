"""

Custom adapters for django-allauth

Integrates allauth with existing user registration system

"""

from allauth.account.adapter import DefaultAccountAdapter
from django.conf import settings
from django.contrib.sites.shortcuts import get_current_site

from .models import Category, UserProfile


class CustomAccountAdapter(DefaultAccountAdapter):
    """

    Custom account adapter to integrate with existing UserProfile system.

    """

    def save_user(self, request, user, form, commit=True):
        """

        Save a new user instance using information provided in the signup form.

        """

        user = super().save_user(request, user, form, commit=False)

        # Save the user first so we have a user ID

        if commit:

            user.save()

            # Create UserProfile if it doesn't exist

            if not hasattr(user, "userprofile"):

                # Get or create default category

                default_category, _ = Category.objects.get_or_create(
                    slug="individual",
                    defaults={
                        "name": "Individual",
                        "description": "Individual users",
                        "icon": "bi-person",
                        "is_active": True,
                    },
                )

                # Create user profile

                UserProfile.objects.create(user=user, category=default_category)

        return user

    def get_login_redirect_url(self, request):
        """

        Redirect users based on their role after login.

        Handles MFA verification for users with MFA enabled.

        """

        import logging

        logger = logging.getLogger(__name__)

        user = request.user

        # Check if MFA is enabled for this user

        try:

            from accounts.mfa.models import MFADevice

            mfa_device = MFADevice.objects.filter(user=user, is_active=True).first()

            if mfa_device:

                # User has MFA enabled - need to verify before allowing access

                from django.contrib.auth import logout

                # Capture user ID before logout

                user_id = user.id

                # Determine the final redirect URL based on user role

                if user.is_superuser:

                    final_redirect = "/admin/"

                elif user.is_staff:

                    final_redirect = "/staff/dashboard/"

                elif hasattr(user, "userprofile") and user.userprofile.category:

                    category_slug = user.userprofile.category.slug

                    if category_slug == "investor":

                        final_redirect = "/dashboard/investor/"

                    elif category_slug == "business":

                        final_redirect = "/dashboard/business/"

                    else:

                        final_redirect = "/dashboard/individual/"

                else:

                    final_redirect = "/dashboard/"

                # Logout user (removes authentication) but preserve session

                logout(request)

                # Set MFA session variables

                request.session["mfa_user_id"] = user_id

                request.session["mfa_pending"] = True

                request.session["mfa_redirect_url"] = final_redirect

                logger.info(f"MFA required for OAuth user {user_id}, redirecting to verify")

                return "/mfa/verify/"

        except Exception as e:

            logger.warning(f"MFA check failed during OAuth login: {str(e)}")

        # No MFA - proceed with normal redirect logic

        if user.is_superuser:

            return "/admin/"

        elif user.is_staff:

            return "/staff/dashboard/"

        else:

            # Check if user has completed their profile

            if hasattr(user, "userprofile"):

                profile = user.userprofile

                if profile.category:

                    category_slug = profile.category.slug

                    if category_slug == "investor":

                        return "/dashboard/investor/"

                    elif category_slug == "business":

                        return "/dashboard/business/"

                    else:

                        return "/dashboard/individual/"

            # Default redirect

            return settings.LOGIN_REDIRECT_URL

    def get_email_verification_redirect_url(self, email_address):
        """

        Redirect URL after email confirmation.

        Redirect to login page with success message. (django-allauth 65 name; it replaces
        get_email_confirmation_redirect_url(request), which is deprecated.)

        """

        return settings.LOGIN_URL

    def send_confirmation_mail(self, request, emailconfirmation, signup):
        """

        Send email confirmation.

        """

        current_site = get_current_site(request)

        activate_url = self.get_email_confirmation_url(request, emailconfirmation)

        ctx = {
            "user": emailconfirmation.email_address.user,
            "activate_url": activate_url,
            "current_site": current_site,
            "key": emailconfirmation.key,
        }

        if signup:

            email_template = "account/email/email_confirmation_signup"

        else:

            email_template = "account/email/email_confirmation"

        self.send_mail(email_template, emailconfirmation.email_address.email, ctx)
