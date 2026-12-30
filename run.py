"""Starts the application. Open http://127.0.0.1:5000 in a browser."""
import sys, threading, webbrowser
if sys.version_info < (3, 10): sys.exit("Python 3.10 or newer is needed. Download it from https://www.python.org/downloads/")
from app import create_app, first_run

if __name__ == "__main__":
    app = create_app()
    try: first_run(app)
    except Exception as e:
        if app.config["DB_TYPE"] != "mysql": raise
        sys.exit(f"Could not use MySQL: {e}\nCheck the [database] section in config.ini, and that the database exists and is empty.")
    host, port = app.config["HOST"], app.config["PORT"]
    url = f"http://127.0.0.1:{port}"
    print(f"\nReady. Open {url} in your browser. Keep this window open; press Ctrl+C to stop.\n")
    if "--no-browser" not in sys.argv: threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=6)
    except ImportError: app.run(host=host, port=port, threaded=True)
