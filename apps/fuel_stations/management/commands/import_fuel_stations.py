"""Management command to idempotently import cleaned US fuel stations into the database."""

import json
from django.core.management.base import BaseCommand, CommandError

from apps.fuel_stations.services.csv_pipeline import import_fuel_stations_from_csv


class Command(BaseCommand):
    help = "Validate, clean, and idempotently import US fuel stations from the assessment CSV."

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv-path",
            type=str,
            default=None,
            help="Optional path to the source CSV file.",
        )

    def handle(self, *args, **options):
        csv_path = options.get("csv_path")
        try:
            result = import_fuel_stations_from_csv(csv_path)
        except Exception as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(self.style.SUCCESS("Fuel station import completed."))
        self.stdout.write(json.dumps(result, indent=2))
