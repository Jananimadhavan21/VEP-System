"""Prepares the project on PythonAnywhere. Run once in a Bash console there:  python deploy_setup.py
Creates .env (secret key, allowed host), checks the database and models, and asks for new passwords."""
import getpass, os, secrets, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(ROOT, ".env")


def make_env():
    if os.path.exists(ENV): print("Kept the existing .env"); return
    host = f"{getpass.getuser().lower()}.{os.environ.get('PYTHONANYWHERE_DOMAIN', 'pythonanywhere.com')}"
    fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # readable by this account only
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"VEP_PRODUCTION=1\nVEP_SECRET_KEY={secrets.token_hex(32)}\nVEP_ALLOWED_HOSTS={host}\nTZ=Asia/Kolkata\n")
    print("Created .env for", host)


def ask_passwords(app):
    from werkzeug.security import check_password_hash, generate_password_hash
    from app.db import DB
    from app.seed import DEMO_USERS, VENDOR_LOGIN
    from app.util import audit
    demo = {u: p for u, _, _, p in DEMO_USERS} | dict([VENDOR_LOGIN])
    db = DB(app.config)
    try:
        for u in db.q("SELECT id, username, password_hash FROM users WHERE active=1 ORDER BY id"):
            if u["username"] not in demo or not check_password_hash(u["password_hash"], demo[u["username"]]): continue
            print(f"\n'{u['username']}' still has the sample password, which anyone can guess.")
            while True:
                a = getpass.getpass("  New password (8 or more characters, Enter = keep the sample one): ")
                if not a: print("  Kept. NOT SAFE on a public site."); break
                if len(a) < 8 or a == demo[u["username"]]: print("  Use at least 8 characters, and not the sample password."); continue
                if a != getpass.getpass("  Again: "): print("  The two did not match."); continue
                db.update("users", u["id"], password_hash=generate_password_hash(a), failed_logins=0, locked_until=None)
                audit(db, "deploy_setup", "Password reset", "user", u["id"], u["username"]); db.commit(); print("  Changed."); break
    finally: db.close()


def main():
    make_env()
    from vep_wsgi import application as app
    from app.db import DB
    db = DB(app.config)
    try:
        print("Database OK:", db.val("SELECT COUNT(*) FROM vendors"), "vendors,", db.val("SELECT COUNT(*) FROM purchase_orders"), "orders,", db.val("SELECT COUNT(*) FROM users"), "users")
        for r in db.q("SELECT version, file_path FROM model_versions WHERE active=1"):
            try:
                import joblib
                joblib.load(os.path.join(app.config["MODELS"], os.path.basename(r["file_path"]))); print("Model OK:", r["version"])
            except Exception as e: print("Model not readable:", r["version"], type(e).__name__, "- use Model Monitoring > Retrain")
    finally: db.close()
    if "--no-passwords" not in sys.argv: ask_passwords(app)
    print(f"""
Setup finished. Put exactly this in the WSGI file (Web page > Code > WSGI configuration file):

import sys
sys.path.insert(0, "{ROOT}")
from vep_wsgi import application
""")


if __name__ == "__main__": main()
