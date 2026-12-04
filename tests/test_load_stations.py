from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command

from config.serverless import prepare_database
from stations.models import FuelStation

PRICES = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
20,PILOT TRAVEL CENTER #1243,"I-8, EXIT 119 & SR-85",Gila Bend,AZ,930,3.899
20,PILOT #1243,"I-8, EXIT 119 & SR-85",Gila Bend,AZ,930,3.799
7,WOODSHED OF BIG CABIN,"I-44, EXIT 283 & US-69",Big Cabin,OK,307,3.00733333
99,LOST STOP,"I-1, EXIT 1",Atlantis,ZZ,,4.00
"""

COORDS = """city,state,lat,lon
Gila Bend,AZ,32.94783,-112.71683
Big Cabin,OK,36.53814,-95.22137
"""


@pytest.fixture
def sheet(tmp_path):
    prices = tmp_path / "prices.csv"
    coords = tmp_path / "coords.csv"
    prices.write_text(PRICES)
    coords.write_text(COORDS)
    return {"prices": prices, "coords": coords}


@pytest.mark.django_db
def test_merges_duplicates_keeping_the_cheaper_price(sheet, capsys):
    call_command("load_stations", **sheet)

    assert FuelStation.objects.count() == 2
    pilot = FuelStation.objects.get(opis_id=20)
    assert pilot.retail_price == Decimal("3.799")
    assert pilot.latitude == pytest.approx(32.94783)
    assert "Skipped 1 stations with unknown towns: Atlantis ZZ" in capsys.readouterr().out


@pytest.mark.django_db
def test_reloading_updates_prices_in_place(sheet, tmp_path):
    call_command("load_stations", **sheet, verbosity=0)
    sheet["prices"].write_text(PRICES.replace("3.00733333", "2.95"))
    call_command("load_stations", **sheet, verbosity=0)

    assert FuelStation.objects.count() == 2
    assert FuelStation.objects.get(opis_id=7).retail_price == Decimal("2.950")


@pytest.mark.django_db
def test_serverless_bootstrap_loads_data_and_a_read_only_demo_user(monkeypatch):
    monkeypatch.setenv("DEMO_ADMIN_USER", "demo")
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "demo-pass-123")

    prepare_database()
    prepare_database()  # second cold start on the same instance is a no-op

    assert FuelStation.objects.count() > 6000
    demo = User.objects.get(username="demo")
    assert demo.is_staff and not demo.is_superuser
    assert demo.has_perm("stations.view_fuelstation")
    assert not demo.has_perm("stations.change_fuelstation")
