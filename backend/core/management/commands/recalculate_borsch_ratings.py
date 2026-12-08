"""
Bring every borsch's stored ratings back in line with its reviews.

Needed once because the denormalised copy could drift for years: until the
Review signals existed, only the API refreshed it, so the 2023-24 catalogue
import and the admin left stale numbers behind. Five borsches were visibly
wrong in production, one of them showing 0.0 — i.e. "never rated" — for a dish
that had a real 4.0 review.

Safe to re-run: it only writes the borsches that are actually out of line.
"""

from django.core.management.base import BaseCommand

from core.models import Borsch
from core.ratings import (
    RATING_FIELDS,
    compute_borsch_profile,
    compute_borsch_ratings,
    counted_reviews,
    recalculate_borsch_ratings,
)


class Command(BaseCommand):
    help = "Recalculate the denormalised Borsch ratings from their reviews."

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help="Report the drift without writing anything.",
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        drifted = 0
        checked = 0

        # No prefetch: only the reviews that count publicly are averaged
        # (core.ratings.public_reviews_q), so each borsch is one filtered
        # query. A few hundred rows; this is a maintenance command.
        for borsch in Borsch.objects.all().iterator(chunk_size=200):
            checked += 1
            wanted = compute_borsch_ratings(borsch)
            before = {field: getattr(borsch, field) for field in RATING_FIELDS}

            differs = any(
                _q(wanted[field]) != _q(before[field]) for field in RATING_FIELDS
            )
            # «Який він» (Borsch.profile) рахується разом із середніми.
            profile_differs = borsch.profile != compute_borsch_profile(borsch)
            if not differs and not profile_differs:
                continue

            drifted += 1
            self.stdout.write(
                f"{borsch.name[:45]!r} @ {borsch.place} "
                f"({counted_reviews(borsch).count()} review(s)): "
                f"overall {_q(before['overall_rating'])} -> {_q(wanted['overall_rating'])}"
                + (" (profile)" if profile_differs else "")
            )
            if not dry_run:
                recalculate_borsch_ratings(borsch)

        verb = "would fix" if dry_run else "fixed"
        self.stdout.write(self.style.SUCCESS(
            f"checked {checked} borsch(es), {verb} {drifted}"
        ))


def _q(value):
    from decimal import Decimal
    return Decimal(value or 0).quantize(Decimal('0.1'))
