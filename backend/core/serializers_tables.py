"""
Серіалізатори «Столу»: вхідні дані POST /api/tables/ і оцінки за столом.

Відповіді API столу збирає core/views_tables.py (table_detail, table_results):
вони залежать від того, хто дивиться (ведучий, гість, наосліп чи ні), тому
це звичайні функції, а не ModelSerializer.
"""

from decimal import Decimal

from rest_framework import serializers

from .facts import needs_confirmation
from .models import Borsch, Place, Review
from .scheme3 import FIELDS as SCHEME3_FIELDS
from .serializers import Scheme3FieldsMixin
from .tables import MAX_BORSCHES, clean_text

RATING_KWARGS = dict(max_digits=3, decimal_places=1, min_value=Decimal('0'), max_value=Decimal('10'))

# Шість критеріїв (саме серед них шукаємо «найсуперечливіший») і загальна.
CRITERIA = (
    'rating_salt',
    'rating_meat',
    'rating_beet',
    'rating_density',
    'rating_aftertaste',
    'rating_serving',
)
SCORE_FIELDS = CRITERIA + ('overall_rating',)


class TableBorschItemSerializer(serializers.Serializer):
    """
    Один борщ у POST /api/tables/: наявний за id або новий за назвою.

    Ціну й грамовку ведучий вписує тут один раз, і вони пишуться в борщ як
    факт (core/facts.py): гостей про них уже ніхто не питає.
    """

    id = serializers.UUIDField(required=False)
    name = serializers.CharField(required=False, max_length=255)
    type_meat = serializers.ChoiceField(choices=Borsch.TYPE_MEAT_CHOICES, required=False)
    price_uah = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False,
        min_value=Decimal('0.01'), max_value=Decimal('100000'),
    )
    weight_grams = serializers.IntegerField(required=False, min_value=1, max_value=10000)

    def validate_name(self, value):
        name = clean_text(value)
        if not name:
            raise serializers.ValidationError('Назва борщу не може бути порожньою.')
        return name

    def validate(self, attrs):
        if bool(attrs.get('id')) == bool(attrs.get('name')):
            raise serializers.ValidationError(
                'Вкажіть або id наявного борщу, або name для нового.'
            )
        if attrs.get('id') and 'type_meat' in attrs:
            raise serializers.ValidationError(
                "type_meat задається лише для нового борщу."
            )
        return attrs


class TableCreateSerializer(serializers.Serializer):
    place = serializers.PrimaryKeyRelatedField(queryset=Place.objects.all())
    borsches = TableBorschItemSerializer(many=True)
    blind = serializers.BooleanField(required=False, default=False)
    title = serializers.CharField(required=False, allow_blank=True, max_length=120, default='')

    def validate_title(self, value):
        return clean_text(value)

    def validate_borsches(self, value):
        if not value:
            raise serializers.ValidationError('На столі має бути хоча б один борщ.')
        if len(value) > MAX_BORSCHES:
            raise serializers.ValidationError(f'На столі може бути до {MAX_BORSCHES} борщів.')
        return value

    def validate(self, attrs):
        """
        Звести кожен пункт до борщу цього закладу. Новий борщ із назвою, яка
        вже є в закладі, не дублюємо, а беремо наявний.
        """
        place = attrs['place']
        at_place = {str(b.id): b for b in Borsch.objects.filter(place=place)}
        by_name = {}
        for borsch in at_place.values():
            by_name.setdefault(borsch.name.strip().casefold(), borsch)

        resolved = []
        errors = []
        seen = set()
        for index, item in enumerate(attrs['borsches']):
            if item.get('id'):
                borsch = at_place.get(str(item['id']))
                if borsch is None:
                    errors.append({'id': ['Такого борщу нема в цьому закладі.']})
                    continue
            else:
                borsch = by_name.get(item['name'].casefold())
            key = str(borsch.id) if borsch else 'new:' + item['name'].casefold()
            if key in seen:
                errors.append({'non_field_errors': ['Цей борщ уже є на столі.']})
                continue
            seen.add(key)
            errors.append({})
            resolved.append((item, borsch))

        if any(errors):
            raise serializers.ValidationError({'borsches': errors})
        attrs['resolved'] = resolved
        return attrs


class TableReviewInputSerializer(Scheme3FieldsMixin, serializers.Serializer):
    """
    POST /api/tables/{code}/reviews/: оцінка одного борщу за столом.

    Ті самі дві схеми, що й у POST /api/reviews/ (Scheme3FieldsMixin): без
    scheme сім rating_* обов'язкові, як і раніше; зі scheme: 3 сирі
    відповіді, а rating_* рахує сервер.
    """

    OPTIONAL_RATING = dict(RATING_KWARGS, required=False, allow_null=True)

    position = serializers.IntegerField(min_value=1)
    rating_salt = serializers.DecimalField(**OPTIONAL_RATING)
    rating_meat = serializers.DecimalField(**OPTIONAL_RATING)
    rating_beet = serializers.DecimalField(**OPTIONAL_RATING)
    rating_density = serializers.DecimalField(**OPTIONAL_RATING)
    rating_aftertaste = serializers.DecimalField(**OPTIONAL_RATING)
    rating_serving = serializers.DecimalField(**OPTIONAL_RATING)
    overall_rating = serializers.DecimalField(**RATING_KWARGS)
    message = serializers.CharField(required=False, allow_blank=True, max_length=2000, default='')
    # Лише для гостей без акаунта; людині з акаунтом ці поля ні до чого.
    guest_name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    guest_token = serializers.CharField(required=False, allow_blank=True, max_length=200)

    def validate_message(self, value):
        return (value or '').strip()

    def validate(self, attrs):
        # Повторна оцінка за столом замінює оцінку цілком, тож як створення.
        return self.apply_scheme(super().validate(attrs))


class TableBorschCardSerializer(serializers.ModelSerializer):
    """
    Борщ на столі, коли його можна показати (стіл не наосліп, закритий, або
    дивиться ведучий). Формати ті самі, що в /api/borsches/.
    """

    price_needs_confirmation = serializers.SerializerMethodField()
    weight_needs_confirmation = serializers.SerializerMethodField()

    class Meta:
        model = Borsch
        fields = [
            'id', 'name', 'type_meat', 'price_uah', 'weight_grams',
            'price_confirmed_at', 'weight_confirmed_at',
            'price_needs_confirmation', 'weight_needs_confirmation',
            'photo_urls', 'overall_rating',
        ]
        read_only_fields = fields

    def get_price_needs_confirmation(self, obj):
        return needs_confirmation(obj.price_uah, obj.price_confirmed_at)

    def get_weight_needs_confirmation(self, obj):
        return needs_confirmation(obj.weight_grams, obj.weight_confirmed_at)


class TableReviewOutSerializer(serializers.ModelSerializer):
    """
    Оцінка за столом у відповіді API. Без id борщу і без назви: за столом
    наосліп борщ відомий лише під номером (position).
    """

    position = serializers.SerializerMethodField()
    counts_publicly = serializers.BooleanField(read_only=True)

    class Meta:
        model = Review
        fields = [
            'id', 'position', *SCORE_FIELDS,
            'scheme', *SCHEME3_FIELDS, 'sides',
            'message', 'guest_name',
            'counts_publicly', 'created_at', 'updated_at',
        ]
        read_only_fields = fields

    def get_position(self, obj):
        return self.context['positions'].get(obj.borsch_id)
