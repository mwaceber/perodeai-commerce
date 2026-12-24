from django.urls import path

from .views import (
    ActivationView,
    CSRFView,
    CurrentIdentityView,
    FactorView,
    LoginView,
    LogoutView,
    PasswordChangeView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    StepUpView,
)

urlpatterns = [
    path("step-up/", StepUpView.as_view(), name="auth-step-up"),
    path("factor/", FactorView.as_view(), name="auth-factor"),
    path(
        "csrf/",
        CSRFView.as_view(),
        name="auth-csrf",
    ),
    path(
        "activate/",
        ActivationView.as_view(),
        name="auth-activate",
    ),
    path(
        "login/",
        LoginView.as_view(),
        name="auth-login",
    ),
    path(
        "logout/",
        LogoutView.as_view(),
        name="auth-logout",
    ),
    path(
        "me/",
        CurrentIdentityView.as_view(),
        name="auth-me",
    ),
    path(
        "password/change/",
        PasswordChangeView.as_view(),
        name="auth-password-change",
    ),
    path(
        "password/reset/request/",
        PasswordResetRequestView.as_view(),
        name="auth-password-reset-request",
    ),
    path(
        "password/reset/confirm/",
        PasswordResetConfirmView.as_view(),
        name="auth-password-reset-confirm",
    ),
]
