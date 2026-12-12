from django.contrib.auth.backends import BaseBackend


class DisabledAuthenticationBackend(BaseBackend):
    """
    Authentication remains disabled until the account lifecycle
    and authentication services have been implemented.
    """

    def authenticate(self, request, **credentials):
        return None

    def get_user(self, user_id):
        return None
