"""
desktop_app.py — Launches Argus as a native desktop window (not a browser tab),
using pywebview to render the UI served directly by app_api.py (same origin,
avoids CORS issues), running in a background thread.
"""

import threading
import time
import webview

from app_api import app as flask_app


def run_api():
    flask_app.run(host="127.0.0.1", port=5100, use_reloader=False, threaded=True)


def main():
    api_thread = threading.Thread(target=run_api, daemon=True)
    api_thread.start()
    time.sleep(1)  # give Flask a moment to start before the window loads it

    webview.create_window(
        "Argus",
        "http://127.0.0.1:5100/",
        width=420,
        height=640,
        resizable=True,
        background_color="#0f1115",
    )
    webview.start()


if __name__ == "__main__":
    main()
