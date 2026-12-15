"""Management command to validate and audit fuel-prices-for-be-assessment.csv."""

import json
from dataclasses import asdict
from django.core.management.base import BaseCommand, CommandError

from apps.fuel_stations.services.csv_pipeline import (
    validate_and_clean_csv,
    write_validation_artifacts,
)


class Command(BaseCommand):
    help = "Validate the fuel prices CSV, filter Canadian/invalid rows, and output an audit report."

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
            summary, valid_records, rejected_records = validate_and_clean_csv(csv_path)
            artifacts = write_validation_artifacts(
                summary,
                valid_records,
                rejected_records,
                report_filename="validation_report.json",
            )
        except Exception as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(self.style.SUCCESS("CSV validation completed successfully."))
        self.stdout.write(json.dumps({"summary": asdict(summary), "artifacts": artifacts}, indent=2))
