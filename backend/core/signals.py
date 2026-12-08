"""
Keep a borsch's denormalised ratings in step with its reviews, on every path.

See `core.ratings` for why this is needed rather than relying on the viewset.
"""

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import Borsch, Review, Table
from .ratings import recalculate_borsch_ratings
from .tips import convert_tips_if_rated


def _refresh(borsch_id):
    """
    Recalculate one borsch, if it is still there.

    Deleting a borsch cascades to its reviews, so `post_delete` fires for rows
    whose parent is already gone — reading `instance.borsch` then raises. There
    is also nothing to keep in sync in that case.
    """
    if not borsch_id:
        return
    borsch = Borsch.objects.filter(pk=borsch_id).first()
    if borsch is not None:
        recalculate_borsch_ratings(borsch)


@receiver(post_save, sender=Borsch)
def enqueue_duplicate_check(sender, instance, created, raw=False, **kwargs):
    """
    Новий Борщ у закладі, де вже є інші: AI подивиться, чи це не той самий
    під іншою назвою (NAV-228, core.borsch_checks). На будь-якому шляху
    створення: Стіл, додавання, миска, адмінка. Фікстури (raw) не чіпаємо.
    """
    if created and not raw:
        from .borsch_checks import enqueue_new_borsch

        enqueue_new_borsch(instance)


@receiver(pre_save, sender=Review)
def remember_previous_borsch(sender, instance, **kwargs):
    """
    A review can be moved to a different borsch in the admin. Without this the
    borsch it left keeps counting a review it no longer has.
    """
    if not instance.pk:
        instance._previous_borsch_id = None
        return
    instance._previous_borsch_id = (
        Review.objects.filter(pk=instance.pk)
        .values_list('borsch_id', flat=True)
        .first()
    )


@receiver(post_save, sender=Review)
def refresh_on_review_save(sender, instance, **kwargs):
    previous_id = getattr(instance, '_previous_borsch_id', None)
    if previous_id and previous_id != instance.borsch_id:
        _refresh(previous_id)
    _refresh(instance.borsch_id)
    _convert_tips(instance.borsch_id)


def _convert_tips(borsch_id):
    """
    The first public rating at a place turns its «тут є Борщ» tips into an
    ordinary pin (core.tips). Same reasoning as the ratings: done here so every
    path that writes a review (API, table, admin, import) gets it.
    """
    place_id = Borsch.objects.filter(pk=borsch_id).values_list('place_id', flat=True).first()
    convert_tips_if_rated(place_id)


@receiver(post_delete, sender=Review)
def refresh_on_review_delete(sender, instance, **kwargs):
    _refresh(instance.borsch_id)


@receiver(post_save, sender=Table)
def refresh_on_table_save(sender, instance, created, **kwargs):
    """
    Closing a table (or flipping `blind` in the admin) changes which of its
    reviews count publicly (core.ratings.public_reviews_q) without touching a
    single review, so the Review signals above never fire. Recalculate every
    borsch that has a review at this table.
    """
    if created:
        return
    borsch_ids = set(
        Review.objects.filter(table=instance).values_list('borsch_id', flat=True)
    )
    for borsch_id in borsch_ids:
        _refresh(borsch_id)
    if borsch_ids:
        convert_tips_if_rated(instance.place_id)
