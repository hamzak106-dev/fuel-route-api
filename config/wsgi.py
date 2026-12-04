import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()

if os.environ.get("VERCEL") and not os.environ.get("DATABASE_URL"):
    from config.serverless import prepare_database

    prepare_database()
