"""
Cold-start setup for serverless hosts with no database of their own.

The station data is static, so each instance builds a SQLite copy in /tmp
the first time it boots: migrate, load the price sheet (under a second), and
optionally create a read-only admin login for demos.
"""

import logging
import os

from django.contrib.auth.models import Permission, User
from django.core.management import call_command

from stations.models import FuelStation

logger = logging.getLogger(__name__)


def prepare_database() -> None:
    call_command("migrate", interactive=False, verbosity=0)
    if not FuelStation.objects.exists():
        call_command("load_stations", verbosity=0)
        logger.info("Loaded %d stations into the instance database", FuelStation.objects.count())
    _ensure_demo_user()


def _ensure_demo_user() -> None:
    username = os.environ.get("DEMO_ADMIN_USER")
    password = os.environ.get("DEMO_ADMIN_PASSWORD")
    if not username or not password or User.objects.filter(username=username).exists():
        return

    user = User.objects.create_user(username, password=password, is_staff=True)
    # Can look at everything in the admin, change nothing.
    user.user_permissions.set(Permission.objects.filter(codename__startswith="view_"))
