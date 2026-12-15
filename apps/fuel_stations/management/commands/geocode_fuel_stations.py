"""Management command to bulk geocode US FuelStation records via US Census Geocoder."""

import json
from dataclasses import asdict
from django.core.management.base import BaseCommand

from apps.fuel_stations.services.census_geocoder import geocode_pending_stations


class Command(BaseCommand):
    help = "Bulk geocode US FuelStation records using the official US Census batch geocoder."

    def add_arguments(self, parser):
        parser.add_argument(
            "--retry-failed",
            action="store_true",
            help="Retry previously unmatched, tie, or failed records.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Maximum number of unique OPIS stations to geocode in this run.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=None,
            help="Number of stations per US Census batch request (max 10000).",
        )
        parser.add_argument(
            "--benchmark",
            type=str,
            default=None,
            help="US Census geocoder benchmark (e.g. Public_AR_Current).",
        )
        parser.add_argument(
            "--no-normalized-retry",
            action="store_true",
            help="Disable normalized highway/exit retry pass against US Census.",
        )
        parser.add_argument(
            "--recover-census-gazetteer",
            action="store_true",
            help="Recover unmatched/tie highway-exit stations using the official US Census Places Gazetteer.",
        )
        parser.add_argument(
            "--gazetteer-only",
            action="store_true",
            help="Skip Census batch HTTP calls and run Gazetteer/fallback recovery only on non-matched rows.",
        )
        parser.add_argument(
            "--recover-city-fallback",
            action="store_true",
            help="Use rate-limited Nominatim city+state fallback for remaining highway-exit stations.",
        )

    def handle(self, *args, **options):
        summary = geocode_pending_stations(
            retry_failed=options["retry_failed"],
            limit=options["limit"],
            batch_size=options["batch_size"],
            benchmark=options["benchmark"],
            recover_normalized=not options["no_normalized_retry"],
            recover_census_gazetteer=options["recover_census_gazetteer"],
            recover_city_fallback=options["recover_city_fallback"],
            gazetteer_only=options["gazetteer_only"],
        )
        self.stdout.write(self.style.SUCCESS("Geocoding run completed."))
        self.stdout.write(json.dumps(asdict(summary), indent=2))
