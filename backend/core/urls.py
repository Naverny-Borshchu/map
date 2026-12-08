"""
Маршрутизація URL для API додатку Core.

Цей файл налаштовує Django REST Framework Router та реєструє
всі ViewSets для автоматичної генерації URL patterns.

Основні ендпоінти:
- /api/places/ - заклади
- /api/borsches/ - борщі
- /api/reviews/ - відгуки
- /api/profile/ - профілі користувачів
- /api/favorites/ - обрані борщі
- /api/place-types/ - типи закладів
- /api/users/ - користувачі
- /api/tables/ - «Стіл»: спільна оцінка на застіллі (core/views_tables.py)
- /api/tips/ - «Я знаю, тут є Борщ» (core/views_tips.py)
- /api/photo-moderation/ - перевірка нових фото (core/views_photos.py)
- /api/borsch-checks/ - AI: двійники Борщу й нові назви (core/views_borsch_checks.py)
"""

from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views_auth import GoogleAuthView, LogoutView, TokenRefreshView
from .views_tables import TableViewSet
from .views_tips import TipViewSet
from .views_photos import PhotoModerationViewSet
from .views_borsch_checks import BorschCheckViewSet
from .viewsets import (
    PlaceTypeViewSet,
    PlaceViewSet,
    BorschViewSet,
    UserProfileViewSet,
    ReviewViewSet,
    FavoriteBorschViewSet,
    UserViewSet,
)
from django.contrib import admin
from .admin_extra import admin_stats_view, admin_analytics_view


# Створення роутера для автоматичної реєстрації ViewSets
router = DefaultRouter()

# Реєстрація ViewSets
# Формат URL: /api/{basename}/
router.register(r'place-types', PlaceTypeViewSet, basename='place-type')
router.register(r'places', PlaceViewSet, basename='place')
router.register(r'borsches', BorschViewSet, basename='borsch')
router.register(r'profile', UserProfileViewSet, basename='profile')
router.register(r'reviews', ReviewViewSet, basename='review')
router.register(r'favorites', FavoriteBorschViewSet, basename='favorite')
router.register(r'users', UserViewSet, basename='user')
router.register(r'tables', TableViewSet, basename='table')
router.register(r'tips', TipViewSet, basename='tip')
router.register(r'photo-moderation', PhotoModerationViewSet, basename='photo-moderation')
router.register(r'borsch-checks', BorschCheckViewSet, basename='borsch-check')


# URL patterns для API
urlpatterns = [
    path('auth/google/', GoogleAuthView.as_view(), name='auth-google'),
    path('auth/logout/', LogoutView.as_view(), name='auth-logout'),
    path('auth/token/refresh/', TokenRefreshView.as_view(), name='token-refresh'),
    # Всі маршрути від роутера
    path('', include(router.urls)),
    path('admin/stats/', admin.site.admin_view(admin_stats_view), name='stats'),
    path('admin/analytics/', admin.site.admin_view(admin_analytics_view), name='analytics'),
]
