import os

import django
import pytest
from django.db import connections

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings.development",
)

django.setup()


@pytest.fixture(autouse=True)
def close_database_connections():
    yield

    connections.close_all()
