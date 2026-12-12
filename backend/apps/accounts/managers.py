from django.contrib.auth.base_user import BaseUserManager


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, principal_id, password=None, **extra_fields):
        if not email or not email.strip():
            raise ValueError("An email address is required.")

        if principal_id is None:
            raise ValueError("An existing identity principal is required.")

        email = self.normalize_email(email).strip().lower()
        extra_fields.setdefault("is_active", False)
        user = self.model(email=email, principal_id=principal_id, **extra_fields)

        if password is None:
            user.set_unusable_password()
        else:
            user.set_password(password)

        user.save(using=self._db)
        return user

    def create_superuser(self, *args, **kwargs):
        raise NotImplementedError(
            "Global Django superuser accounts are not supported."
            "Use the controlled PerodeAI administration workflow."
        )
