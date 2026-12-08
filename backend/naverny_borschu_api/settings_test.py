"""
Тестові налаштування Django.

Використовують SQLite, щоб тести не залежали від зовнішнього PostgreSQL
та прав доступу на сервері БД.
Ключ підставляється тут, до імпорту основних налаштувань: у них свідомо немає
запасного значення для бойового середовища (див. коментар біля SECRET_KEY).
"""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-not-a-secret")

from .settings import *  # noqa


# Окрема тестова БД у файлі (стабільно працює на Windows/Linux/macOS).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "test_db.sqlite3",
    }
}

# Фіксований audience для unit-тестів (реальна верифікація не викликається — mock).
GOOGLE_OAUTH_CLIENT_IDS = ["test-google-client-id.apps.googleusercontent.com"]

# Фото на перевірці в тестах лягають у тимчасовий каталог, а не в репозиторій
# (тести, яким важливо, ставлять свій через override_settings).
import tempfile as _tempfile  # noqa: E402
PENDING_PHOTOS_ROOT = Path(_tempfile.mkdtemp(prefix="nb-test-pending-"))
