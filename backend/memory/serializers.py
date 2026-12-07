from decimal import ROUND_HALF_UP, Decimal

from rest_framework import serializers

from . import rules
from .models import MemoryPin


def round2(value):
    return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


class MemoryPinPublicSerializer(serializers.ModelSerializer):
    """Те, що бачить будь-хто: без статусу модерації, без відбитків."""

    from_lat = serializers.FloatField()
    from_lng = serializers.FloatField()
    to_lat = serializers.FloatField(allow_null=True)
    to_lng = serializers.FloatField(allow_null=True)

    class Meta:
        model = MemoryPin
        fields = ['id', 'from_name', 'from_lat', 'from_lng', 'to_name', 'to_lat', 'to_lng',
                  'since', 'who', 'text', 'signature', 'created_at']


class MemoryPinCreateSerializer(serializers.Serializer):
    """
    Що приходить з форми. Помилки мають коди (rules.*), за ними фронтенд
    показує людині зрозуміле пояснення своєю мовою.
    """

    from_name = serializers.CharField(max_length=200, allow_blank=True)
    from_lat = serializers.FloatField()
    from_lng = serializers.FloatField()
    to_name = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    to_lat = serializers.FloatField(required=False, allow_null=True, default=None)
    to_lng = serializers.FloatField(required=False, allow_null=True, default=None)
    since = serializers.IntegerField(required=False, allow_null=True, default=None)
    who = serializers.CharField(max_length=16, required=False, default='babusya')
    text = serializers.CharField(max_length=2000, allow_blank=True)
    signature = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    lang = serializers.CharField(max_length=5, required=False, default='uk')
    token = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')
    website = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')

    def validate(self, data):
        errors = {}
        code = rules.name_error(data.get('from_name'))
        if code:
            errors['from_name'] = code
        code = rules.coords_error(data.get('from_lat'), data.get('from_lng'))
        if code:
            errors['from_lat'] = code

        has_to = data.get('to_lat') is not None or data.get('to_lng') is not None or rules.squash(data.get('to_name'))
        if has_to:
            code = rules.name_error(data.get('to_name'))
            if code:
                errors['to_name'] = code
            code = rules.coords_error(data.get('to_lat'), data.get('to_lng'))
            if code:
                errors['to_lat'] = code

        code = rules.text_error(data.get('text'))
        if code:
            errors['text'] = code
        sig = rules.squash(data.get('signature'))
        if sig:  # підпис необов'язковий; одна літера теж годиться
            if len(sig) > rules.SIGNATURE_MAX:
                errors['signature'] = 'name_length'
            elif rules.has_contact_or_link(sig):
                errors['signature'] = 'link'
            elif rules.has_russian_letters(sig):
                errors['signature'] = 'language'

        since = data.get('since')
        if since is not None and not (rules.SINCE_MIN <= since <= rules.SINCE_MAX):
            errors['since'] = 'since'
        if data.get('who') not in rules.WHO_CODES:
            errors['who'] = 'who'
        if errors:
            raise serializers.ValidationError(errors)

        clean = {
            'from_name': rules.squash(data['from_name']),
            'from_lat': round2(data['from_lat']),
            'from_lng': round2(data['from_lng']),
            'to_name': '',
            'to_lat': None,
            'to_lng': None,
            'since': since,
            'who': data['who'],
            'text': rules.squash(data['text']),
            'signature': rules.squash(data.get('signature')),
            'lang': 'en' if str(data.get('lang', '')).lower().startswith('en') else 'uk',
            'token': data.get('token') or '',
            'website': data.get('website') or '',
        }
        if has_to:
            clean.update(to_name=rules.squash(data['to_name']), to_lat=round2(data['to_lat']), to_lng=round2(data['to_lng']))
            # «там само»: переїзду немає, лишаємо один пін без лінії
            if clean['to_lat'] == clean['from_lat'] and clean['to_lng'] == clean['from_lng']:
                clean.update(to_name='', to_lat=None, to_lng=None)
        return clean


class MemoryReportSerializer(serializers.Serializer):
    REASONS = ['spam', 'offensive', 'fake', 'private', 'other']
    reason = serializers.ChoiceField(choices=REASONS, required=False, default='other')
