from django.urls import path

from . import serializers as s
from .views import command_view, read_view

COMMANDS = [
    ("enable/", "enable", s.EnableAccountingSerializer),
    ("accounts/create/", "account.create", s.AccountCreateSerializer),
    ("accounts/status/", "account.status", s.AccountStatusSerializer),
    ("journals/post/", "post", s.JournalPostSerializer),
    ("journals/reverse/", "reverse", s.JournalReverseSerializer),
    ("periods/close/", "close", s.PeriodCloseSerializer),
]

READS = [
    ("accounts/", "accounts", s.AccountReadSerializer),
    ("journals/", "journals", s.JournalReadSerializer),
    ("trial-balance/", "trial_balance", s.TrialBalanceSerializer),
    ("settings/", "settings", s.AccountingSettingsSerializer),
]

urlpatterns = [
    path(
        route,
        command_view(action, serializer).as_view(),
        name="accounting-" + action.replace(".", "-"),
    )
    for route, action, serializer in COMMANDS
]

urlpatterns += [
    path(
        route,
        read_view(resource, serializer).as_view(),
        name="accounting-read-" + resource,
    )
    for route, resource, serializer in READS
]
