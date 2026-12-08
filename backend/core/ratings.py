"""
One definition of a borsch's stored rating, and the only place that writes it.

`Borsch` keeps its six criteria plus the overall score denormalised, so the map
can sort and colour hundreds of pins without touching `Review`. That copy is
only ever correct if *everything* that changes a review refreshes it.

Until now only `ReviewViewSet` did. Everything that writes reviews by another
door — the 2023-24 catalogue import, the Django admin, a management command, a
shell session — left the copy behind, silently and permanently. Five borsches
were showing the wrong score in production because of exactly that: the stored
value equalled one imported review instead of the average of two, and one dish
with a real 4.0 review was displaying 0.0, i.e. reading as never rated.

So the recalculation lives here and is wired to the model's own signals in
`core.signals`. Any path that saves or deletes a review now keeps the copy
honest, including paths nobody has written yet.
"""

from decimal import Decimal

from django.db.models import Q

RATING_FIELDS = (
    'rating_salt',
    'rating_meat',
    'rating_beet',
    'rating_density',
    'rating_aftertaste',
    'rating_serving',
    'overall_rating',
)


def table_visibility_q():
    """
    Which reviews may be seen at all, judged only by the «Стіл» (table) they
    belong to. Used as is for the author's own «Мої оцінки» (?mine=true), and
    as the first half of `public_reviews_q`.

    - Every review made outside a «Стіл» (table): as before.
    - Every review of a closed table, guests included. A guest has no account,
      so their scores only count once the host has closed the table; a
      half-finished table cannot swing a public rating, and a host who sees a
      table filled with junk can leave it open or ask staff to delete it.
    - A signed-in review of an open table that is *not* blind counts at once:
      the person is accountable, and the rating should not depend on the host
      remembering to press «Закрити стіл».
    - Nothing from an open *blind* table, not even signed-in reviews: the map's
      rating_count and the person's own «Мої оцінки» (?mine=true, which prints
      borsch_name) would otherwise reveal which bowl was which mid-tasting.
    """
    from .models import Table

    return (
        Q(table__isnull=True)
        | Q(table__status=Table.STATUS_CLOSED)
        | Q(table__blind=False, user__isnull=False)
    )


def public_reviews_q():
    """
    Which reviews count towards a borsch's public rating, and show up in the
    public review list. One rule, used by the stored aggregate, by the
    `ratings[]` / `rating_count` the map reads, and by /api/reviews/.

    The table rule above, plus: nothing flagged for moderation (`is_flagged`).
    A flagged review stays in the database and in its author's «Мої оцінки»,
    but neither counts nor shows publicly until staff unflag it in the admin.
    Why (NAV-217, 16.11.2026): the anonymous-review throttle flagged 15 repeat
    or bulk ratings from single test devices in July and August, yet every one
    of them still counted, e.g. a borsch shown at 8.0 was 5.0 without them.
    Flagging in the admin is also the way to pull a review out without deleting it.

    `Review.counts_publicly` is the same rule for one loaded review.
    """
    return table_visibility_q() & Q(is_flagged=False)


def counted_reviews(borsch):
    """The borsch's reviews that count publicly (see `public_reviews_q`)."""
    return borsch.reviews.filter(public_reviews_q())


def compute_borsch_ratings(borsch):
    """
    What the stored ratings *should* be: the mean of every review that counts
    publicly (see `public_reviews_q`), or zero when there are none. Returns a
    dict; writes nothing.

    Separated from the write so the backfill command can report drift without
    touching the database.
    """
    return _averages(list(counted_reviews(borsch)))


def _averages(reviews):
    """
    Each field averaged over the reviews that have a value for it.

    Since «Оцінювання 3.0» (16.11.2026) the six criteria are nullable: a
    scheme-3 review leaves a skipped component empty instead of inventing a
    number, and «no meat» leaves rating_meat empty so a meatless borsch is not
    dragged down. overall_rating is never null, so its divisor is still every
    review. A field nobody answered stays 0, as before (the app shows «—»).
    """
    result = {}
    for field in RATING_FIELDS:
        values = [getattr(review, field) for review in reviews if getattr(review, field) is not None]
        result[field] = (
            sum(values, Decimal('0')) / Decimal(len(values)) if values else Decimal('0')
        )
    return result


def compute_borsch_profile(borsch, reviews=None):
    """The borsch's «Який він» profile (core.scheme3), from public reviews only."""
    from .scheme3 import compute_profile
    return compute_profile(counted_reviews(borsch) if reviews is None else reviews)


def recalculate_borsch_ratings(borsch):
    """
    Bring the stored ratings in line with the reviews. Idempotent, and a no-op
    write when nothing changed, so the signals can call it freely.

    Returns True when something actually moved — the backfill command counts
    those, and it keeps a borsch's `updated_at` from churning on every save.
    """
    reviews = list(counted_reviews(borsch))
    wanted = _averages(reviews)
    profile = compute_borsch_profile(borsch, reviews)
    changed = [
        field for field, value in wanted.items()
        # DecimalField(3, 1) rounds on save, so compare at the stored precision
        # rather than at full division precision, or every run looks dirty.
        if _quantize(value) != _quantize(getattr(borsch, field))
    ]
    profile_changed = borsch.profile != profile
    if not changed and not profile_changed:
        return False

    for field, value in wanted.items():
        setattr(borsch, field, _quantize(value))
    borsch.profile = profile
    borsch.save(update_fields=list(wanted.keys()) + ['profile'])
    return True


def _quantize(value):
    return Decimal(value or 0).quantize(Decimal('0.1'))
