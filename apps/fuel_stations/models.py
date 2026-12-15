"""Database models for fuel stations and CSV import / geocoding audit runs."""

from django.db import models


class GeocodingStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    MATCHED = "matched", "Matched"
    UNMATCHED = "unmatched", "Unmatched"
    TIE = "tie", "Ambiguous (Tie)"
    FAILED = "failed", "Failed"


class FuelStation(models.Model):
    """Represents a US fuel station price record from the OPIS CSV dataset."""

    source_station_id = models.PositiveIntegerField(
        db_index=True,
        help_text="Original OPIS Truckstop ID from the source CSV.",
    )
    station_name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=120, db_index=True)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(db_index=True)
    retail_price = models.DecimalField(
        max_digits=12,
        decimal_places=8,
        db_index=True,
        help_text="Retail fuel price in USD per gallon.",
    )
    record_hash = models.CharField(
        max_length=64,
        unique=True,
        help_text="SHA-256 fingerprint of normalized CSV fields to enforce exact-duplicate idempotency.",
    )

    latitude = models.FloatField(null=True, blank=True, db_index=True)
    longitude = models.FloatField(null=True, blank=True, db_index=True)
    location = models.JSONField(
        null=True,
        blank=True,
        help_text="GeoJSON Point representation: {'type': 'Point', 'coordinates': [lon, lat]}.",
    )

    geocoding_status = models.CharField(
        max_length=20,
        choices=GeocodingStatus.choices,
        default=GeocodingStatus.PENDING,
        db_index=True,
    )
    geocoding_quality = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Match quality / provider detail (e.g., Census_Exact, Census_Non_Exact, Nominatim_City).",
    )
    matched_address = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Standardized address returned by the geocoder.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "fuel_stations"
        ordering = ["source_station_id", "retail_price", "id"]
        indexes = [
            models.Index(
                fields=["geocoding_status", "latitude", "longitude"],
                name="idx_station_geo_status_coords",
            ),
            models.Index(
                fields=["state", "city"],
                name="idx_station_state_city",
            ),
            models.Index(
                fields=["source_station_id", "retail_price"],
                name="idx_station_source_price",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(retail_price__gt=0),
                name="chk_fuel_station_positive_price",
            ),
        ]

    def set_coordinates(
        self,
        latitude: float,
        longitude: float,
        status: str = GeocodingStatus.MATCHED,
        quality: str = "",
        matched_address: str = "",
    ) -> None:
        """Persist validated coordinates and GeoJSON Point representation."""
        self.latitude = round(float(latitude), 7)
        self.longitude = round(float(longitude), 7)
        self.location = {
            "type": "Point",
            "coordinates": [self.longitude, self.latitude],
        }
        self.geocoding_status = status
        self.geocoding_quality = quality[:100]
        self.matched_address = matched_address[:255]

    def __str__(self) -> str:
        return f"[{self.source_station_id}] {self.station_name} ({self.city}, {self.state}) - ${self.retail_price}"
