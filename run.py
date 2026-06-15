#!/usr/bin/env python3
"""Launch the local valuation app: start the server and open the browser.

Usage::

    python run.py                 # serves on http://127.0.0.1:8000 and opens it
    python run.py --port 8080     # custom port
    python run.py --no-browser    # don't auto-open a browser

This is the "local app" entry point. Under the hood it just runs the FastAPI
app (``app.main:app``) with uvicorn; the dashboard is served at ``/``.
"""

from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local equity-valuation app.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the browser.")
    parser.add_argument("--reload", action="store_true", help="Auto-reload on code changes (dev).")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}/"
    if not args.no_browser:
        # Open the browser shortly after the server starts accepting connections.
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    print(f"\n  Equity Valuation app → {url}")
    print("  (Ctrl+C to stop)\n")
    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
