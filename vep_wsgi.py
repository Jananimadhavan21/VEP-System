"""Entry point for a public web server such as PythonAnywhere. On your own computer use run.py."""
import os, time

ROOT = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(ROOT, ".env"), encoding="utf-8") as f:  # made by deploy_setup.py; holds the secret key
    for line in f:
        name, eq, value = line.strip().partition("=")
        if eq and not name.startswith("#"): os.environ.setdefault(name.strip(), value.strip())
if hasattr(time, "tzset"): time.tzset()  # use TZ from .env, because the server clock runs in UTC

from app import create_app
from app.db import DB

application = create_app()
_db = DB(application.config)
try:
    # Never create sample accounts on a public server.
    if not _db.has_schema(): raise RuntimeError("The database has no tables. Upload instance/procurement.db first.")
finally: _db.close()
