from django.db import models


class FuelStation(models.Model):
    """A truck stop from the OPIS price sheet, placed at its town's coordinates."""

    opis_id = models.PositiveIntegerField("OPIS ID", unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(null=True, blank=True)
    retail_price = models.DecimalField(max_digits=6, decimal_places=3, help_text="USD per gallon")
    latitude = models.FloatField()
    longitude = models.FloatField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["state", "city", "name"]
        indexes = [
            # Bounding-box prefilter when we pull candidates for a route.
            models.Index(fields=["latitude", "longitude"], name="station_lat_lon_idx"),
            models.Index(fields=["retail_price"], name="station_price_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.city}, {self.state})"
