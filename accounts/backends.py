from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import User
from django.db.models import Q


class CaseInsensitiveAuthBackend(ModelBackend):
    """
    Custom authentication backend that allows case-insensitive login
    with username or email.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        """
        Authenticate user with case-insensitive username or email.
        """
        if username is None or password is None:
            return None

        try:
            # Try to find user by case-insensitive username or email
            user = User.objects.get(Q(username__iexact=username) | Q(email__iexact=username))
        except User.DoesNotExist:
            # Run the default password hasher once to reduce the timing
            # difference between an existing and a nonexistent user
            User().set_password(password)
            return None
        except User.MultipleObjectsReturned:
            # A person can have accounts of different types with one email address. A username is
            # exact, so it wins; otherwise the password tells which account is meant.
            try:
                user = User.objects.get(username__iexact=username)
            except (User.DoesNotExist, User.MultipleObjectsReturned):
                matches = [
                    candidate
                    for candidate in User.objects.filter(email__iexact=username)
                    if candidate.is_active and candidate.check_password(password)
                ]
                if len(matches) > 1 and request is not None:
                    # Same password too: EmailAwareLoginForm asks for the username
                    request.accounts_to_choose_from = matches
                if len(matches) != 1:
                    return None
                user = matches[0]

        # Check password and return user if valid
        if user.check_password(password) and self.user_can_authenticate(user):
            return user

        return None
