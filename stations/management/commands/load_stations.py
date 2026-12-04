import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from stations.models import FuelStation

DATA_DIR = Path(settings.BASE_DIR) / "data"
UPDATE_FIELDS = ["name", "address", "city", "state", "rack_id", "retail_price", "latitude", "longitude"]


class Command(BaseCommand):
    help = "Load the OPIS fuel price sheet into the database, using data/city_coords.csv for coordinates."

    def add_arguments(self, parser):
        parser.add_argument("--prices", type=Path, default=DATA_DIR / "fuel-prices-for-be-assessment.csv")
        parser.add_argument("--coords", type=Path, default=DATA_DIR / "city_coords.csv")
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Delete existing stations first instead of upserting.",
        )

    def handle(self, *args, prices: Path, coords: Path, replace: bool, verbosity: int = 1, **options):
        for path in (prices, coords):
            if not path.exists():
                raise CommandError(f"{path} not found")

        towns = self._read_coords(coords)
        cheapest, total_rows = self._read_prices(prices)

        stations, unplaced = [], set()
        for row in cheapest.values():
            point = towns.get((row["city"], row["state"]))
            if point is None:
                unplaced.add(f"{row['city']} {row['state']}")
                continue
            stations.append(FuelStation(**row, latitude=point[0], longitude=point[1]))

        with transaction.atomic():
            if replace:
                FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(
                stations,
                batch_size=1000,
                update_conflicts=True,
                unique_fields=["opis_id"],
                update_fields=UPDATE_FIELDS,
            )

        if not verbosity:
            return
        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(stations)} stations "
                f"({total_rows} rows in sheet, {total_rows - len(cheapest)} duplicates merged)."
            )
        )
        skipped = len(cheapest) - len(stations)
        if skipped:
            self.stdout.write(
                self.style.WARNING(f"Skipped {skipped} stations with unknown towns: {', '.join(sorted(unplaced))}")
            )

    @staticmethod
    def _read_coords(path: Path) -> dict[tuple[str, str], tuple[float, float]]:
        with path.open(newline="") as fh:
            return {(r["city"], r["state"]): (float(r["lat"]), float(r["lon"])) for r in csv.DictReader(fh)}

    @staticmethod
    def _read_prices(path: Path) -> tuple[dict[int, dict], int]:
        """Rows keyed by OPIS ID. The sheet lists some stops more than once
        (same ID, slightly different names); the cheapest listing wins."""
        cheapest: dict[int, dict] = {}
        total = 0
        with path.open(newline="") as fh:
            for raw in csv.DictReader(fh):
                total += 1
                try:
                    opis_id = int(raw["OPIS Truckstop ID"])
                    price = Decimal(raw["Retail Price"]).quantize(Decimal("0.001"))
                except (ValueError, InvalidOperation, TypeError):
                    continue
                if opis_id in cheapest and cheapest[opis_id]["retail_price"] <= price:
                    continue
                rack = (raw.get("Rack ID") or "").strip()
                cheapest[opis_id] = {
                    "opis_id": opis_id,
                    "name": raw["Truckstop Name"].strip(),
                    "address": raw["Address"].strip(),
                    "city": raw["City"].strip(),
                    "state": raw["State"].strip(),
                    "rack_id": int(rack) if rack.isdigit() else None,
                    "retail_price": price,
                }
        return cheapest, total
