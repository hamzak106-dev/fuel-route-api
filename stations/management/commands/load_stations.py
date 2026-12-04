from decimal import Decimal
from pathlib import Path

import pandas as pd
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from stations.models import FuelStation

DATA_DIR = Path(settings.BASE_DIR) / "data"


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

    def handle(self, *args, prices: Path, coords: Path, replace: bool, **options):
        for path in (prices, coords):
            if not path.exists():
                raise CommandError(f"{path} not found")

        sheet = pd.read_csv(prices, dtype=str).rename(
            columns={
                "OPIS Truckstop ID": "opis_id",
                "Truckstop Name": "name",
                "Address": "address",
                "City": "city",
                "State": "state",
                "Rack ID": "rack_id",
                "Retail Price": "retail_price",
            }
        )
        for col in ("name", "address", "city", "state"):
            sheet[col] = sheet[col].fillna("").str.strip()
        sheet["retail_price"] = pd.to_numeric(sheet["retail_price"], errors="coerce")
        sheet = sheet.dropna(subset=["opis_id", "retail_price"])

        # The sheet lists some stops more than once (same OPIS ID, slightly
        # different names). Keep the cheapest listing for each ID.
        total_rows = len(sheet)
        sheet = sheet.sort_values("retail_price").drop_duplicates("opis_id", keep="first")

        city_coords = pd.read_csv(coords, dtype={"city": str, "state": str})
        sheet = sheet.merge(city_coords, on=["city", "state"], how="left")

        unplaced = sheet[sheet["lat"].isna()]
        sheet = sheet.dropna(subset=["lat", "lon"])

        stations = [
            FuelStation(
                opis_id=int(row.opis_id),
                name=row.name,
                address=row.address,
                city=row.city,
                state=row.state,
                rack_id=int(row.rack_id) if pd.notna(row.rack_id) else None,
                retail_price=Decimal(str(round(row.retail_price, 3))),
                latitude=float(row.lat),
                longitude=float(row.lon),
            )
            for row in sheet.itertuples(index=False)
        ]

        with transaction.atomic():
            if replace:
                FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(
                stations,
                batch_size=1000,
                update_conflicts=True,
                unique_fields=["opis_id"],
                update_fields=["name", "address", "city", "state", "rack_id", "retail_price", "latitude", "longitude"],
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(stations)} stations "
                f"({total_rows} rows in sheet, {total_rows - len(stations) - len(unplaced)} duplicates merged)."
            )
        )
        if len(unplaced):
            towns = ", ".join(sorted({f"{r.city} {r.state}" for r in unplaced.itertuples()}))
            self.stdout.write(self.style.WARNING(f"Skipped {len(unplaced)} stations with unknown towns: {towns}"))
