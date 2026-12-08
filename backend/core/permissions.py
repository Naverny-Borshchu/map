"""
Класи дозволів (permissions) для Django REST Framework.

Цей файл містить кастомні дозволи для контролю доступу до API ендпоінтів.

Використання:
    permission_classes = [IsAuthenticatedOrReadOnlyUA]
"""

from rest_framework import permissions


class IsAuthenticatedOrReadOnlyUA(permissions.BasePermission):
    """
    Дозвіл для авторизованих користувачів або тільки читання.
    
    Логіка:
    - Без авторизації: дозволені тільки безпечні методи (GET, HEAD, OPTIONS)
    - З авторизацією: дозволені всі методи
    
    Використовується для публічних ендпоінтів з можливістю
    створення/оновлення тільки для авторизованих користувачів.
    """
    
    def has_permission(self, request, view):
        """
        Перевірка дозволу на рівні запиту.
        
        Безпечні методи (GET, HEAD, OPTIONS) дозволені всім.
        Для модифікуючих методів (POST, PUT, PATCH, DELETE)
        потрібна авторизація.
        """
        # Безпечні методи дозволені всім (тільки читання)
        if request.method in permissions.SAFE_METHODS:
            return True
        
        # Для модифікуючих методів потрібна авторизація
        return (
            request.user
            and request.user.is_authenticated
            and request.user.is_active
        )


class CanEditButOnlyStaffDeletes(permissions.BasePermission):
    """
    Заклади й борщі: читають усі, додають і доповнюють усі, хто увійшов,
    а видаляють і повністю перезаписують лише модератори (staff).

    Чому так. Раніше тут стояв IsAuthenticatedOrReadOnlyUA, тож будь-хто з
    акаунтом Google міг видалити будь-який борщ чи заклад на мапі разом з
    усіма оцінками (каскадом), або перезаписати його через PUT. Поля
    created_by у моделі нема, тож «лише автор» перевірити нічим.

    Що лишається відкритим для всіх, хто увійшов, і чому:
    - POST: додати заклад чи борщ (основний сценарій мапи);
    - PATCH лише фактів: ціна й грамовка борщу (`price_uah`, `weight_grams`),
      щоб вписати відсутнє чи підтвердити (core/facts.py);
    - POST confirm_facts і upload_photo (фото лише додається, і лише справжнє).
    - POST rename: від staff одразу, від решти лише пропозиція в чергу AI (NAV-228).
    Застосунок (map/frontend) не викликає ні PUT, ні DELETE для закладів і
    борщів (перевірено 14.11.2026 на main і develop), тож для нього нічого не
    змінюється.

    PATCH «особи» картки лише staff (з 14.11.2026): назва, заклад, тип м'яса
    й список фото борщу; назва, адреса, координати, місто, країна й тип
    закладу. Інакше будь-який акаунт міг перейменувати чужий борщ, стерти
    йому всі фото (photo_urls: []) чи підставити чужі посилання, або
    перенести заклад на іншу вулицю. Які поля чиї, в'юсет каже сам:
    `identity_fields` (лише staff). Поля, яких серіалізатор не пише (оцінки,
    дати, невідомі ключі), як і раніше просто ігноруються.
    Застосунок шле PATCH борщу лише з price_uah / weight_grams (гілка етапу 1
    feat/bowl-two-moments, «Ціна досі 185 грн?»), а PATCH закладу не шле
    зовсім (main і develop, 14.11.2026).

    Виняток з «особи» (з 14.11.2026): `creator_settable_once` в'юсету. Автор
    борщу (Borsch.created_by) може один раз обрати тип м'яса, поки він
    «інше»: PATCH лише з type_meat (саме поле, без інших), значення один із
    чотирьох кодів. Після цього поле знову лише для staff. Автора видно
    тільки в об'єкта, тож рішення в has_object_permission.

    Те саме при створенні: поля з `staff_only_on_create` в'юсету (у борщу
    photo_urls) від звичайного акаунта дають 403, якщо вони непорожні.
    Порожнє чи відсутнє поле працює як і раніше: застосунок створює борщ без
    photo_urls, а фото додає через upload_photo. Інакше будь-хто міг створити
    борщ із довільними посиланнями на картинки.
    """

    STAFF_ONLY_METHODS = ('DELETE', 'PUT')

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True

        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False

        if request.method in self.STAFF_ONLY_METHODS:
            if request.method == 'PUT':
                self.message = (
                    'Повністю перезаписати картку може лише модератор. '
                    'Щоб змінити окремі поля, надішліть PATCH.'
                )
            else:
                self.message = 'Видалити заклад чи борщ може лише модератор.'
            return bool(user.is_staff)

        if (
            request.method == 'POST'
            and getattr(view, 'action', None) == 'create'
            and not user.is_staff
        ):
            data = request.data
            blocked = sorted(
                field for field in getattr(view, 'staff_only_on_create', ())
                if hasattr(data, 'get') and data.get(field) not in (None, '', [], {})
            )
            if blocked:
                self.message = getattr(
                    view, 'create_message',
                    'Ці поля при створенні задає лише модератор.',
                ) + ' Поля: ' + ', '.join(blocked) + '.'
                return False

        if request.method == 'PATCH' and not user.is_staff:
            identity = getattr(view, 'identity_fields', ())
            data = request.data
            sent = set(data.keys()) if hasattr(data, 'keys') else set()
            blocked = sorted(sent & set(identity))
            once = getattr(view, 'creator_settable_once', None)
            if once and blocked == [once[0]] and sent == {once[0]}:
                # Може бути «автор обирає тип м'яса»: вирішить has_object_permission.
                request._creator_settable_once = once
                return True
            if blocked:
                self.message = getattr(
                    view, 'identity_message',
                    'Змінити ці поля може лише модератор.',
                ) + ' Поля: ' + ', '.join(blocked) + '.'
                return False

        return True

    def has_object_permission(self, request, view, obj):
        once = getattr(request, '_creator_settable_once', None)
        if request.method != 'PATCH' or not once or request.user.is_staff:
            return True
        field, open_value, allowed = once
        if getattr(obj, 'created_by_id', None) != request.user.pk:
            # Не автор: звичайне правило «особи», те саме повідомлення.
            self.message = getattr(
                view, 'identity_message', 'Змінити ці поля може лише модератор.',
            ) + f' Поля: {field}.'
            return False
        if getattr(obj, field) != open_value:
            self.message = "Тип м'яса вже обрано; змінити його може лише модератор."
            return False
        if request.data.get(field) not in allowed:
            self.message = "Оберіть один із типів: " + ', '.join(allowed) + '.'
            return False
        return True


class IsOwnerOrReadOnly(permissions.BasePermission):
    """
    Дозвіл тільки для власника об'єкта або тільки читання.
    
    Логіка:
    - Без авторизації: тільки читання
    - З авторизацією: модифікація тільки якщо користувач є власником
    
    Вимагає, щоб модель мала поле 'user' або 'owner'.
    """
    
    def has_permission(self, request, view):
        """Перевірка на рівні запиту."""
        # Безпечні методи дозволені всім
        if request.method in permissions.SAFE_METHODS:
            return True
        
        # Для модифікуючих методів потрібна авторизація
        return (
            request.user
            and request.user.is_authenticated
            and request.user.is_active
        )
    
    def has_object_permission(self, request, view, obj):
        """
        Перевірка дозволу на рівні об'єкта.
        
        Для модифікуючих методів перевіряємо, чи є користувач власником.
        """
        # Безпечні методи дозволені всім
        if request.method in permissions.SAFE_METHODS:
            return True
        
        # Перевірка власності (спроба знайти поле user або owner)
        owner = getattr(obj, 'user', None) or getattr(obj, 'owner', None)
        
        return owner == request.user


class IsAdminOrReadOnly(permissions.BasePermission):
    """
    Дозвіл тільки для адміністраторів або тільки читання.
    
    Логіка:
    - Без авторизації: тільки читання
    - З авторизацією (не адмін): тільки читання
    - Адміністратор: всі методи
    """
    
    def has_permission(self, request, view):
        """Перевірка на рівні запиту."""
        # Безпечні методи дозволені всім
        if request.method in permissions.SAFE_METHODS:
            return True
        
        # Для модифікуючих методів потрібні права адміністратора
        return request.user and request.user.is_staff
