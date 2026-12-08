"""
Тести на PostgreSQL, тій самій базі, що на проді (CI job test-postgres).

settings_test бере SQLite, а SQLite не виконує SELECT ... FOR UPDATE зовсім, тож
помилки блокувань там не видно. 24.11.2026 (NAV-228) так на прод потрапило
`select_for_update()` разом із `select_related` на nullable FK: на SQLite 34 тести
зелені, на Postgres кожне рішення сторожа давало 500 («FOR UPDATE cannot be
applied to the nullable side of an outer join»).

Параметри бази з оточення: NB_TEST_PG_HOST, NB_TEST_PG_PORT, NB_TEST_PG_USER,
NB_TEST_PG_PASSWORD, NB_TEST_PG_NAME. Користувач має мати право CREATEDB.
"""

import os

from .settings_test import *  # noqa

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("NB_TEST_PG_NAME", "nbtest"),
        "USER": os.environ.get("NB_TEST_PG_USER", "nbtest"),
        "PASSWORD": os.environ.get("NB_TEST_PG_PASSWORD", ""),
        "HOST": os.environ.get("NB_TEST_PG_HOST", "127.0.0.1"),
        "PORT": os.environ.get("NB_TEST_PG_PORT", "5432"),
    }
}
