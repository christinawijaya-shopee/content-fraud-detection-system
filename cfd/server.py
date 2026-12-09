"""Local web server: serves the dashboard and a small JSON API.

    python -m cfd.server --input data/dummy_user_days.csv --port 8000

Data and rules are re-read when the files change, so dropping in a new CSV or
editing config/cycle_rules.csv takes effect on the next refresh. If a reload
fails (bad CSV or invalid rules) the last valid data keeps being served and the
error is reported by /api/status. Binds to localhost only.
"""
from __future__ import annotations

import argparse
import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import whitebox
from .api import available_dates, build_day
from .blackbox import make_detector
from .config import load_cycle_rules
from .contract import load_user_days

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class State:
    """Holds the latest valid data; reloads when source files change."""

    def __init__(self, input_csv: Path, rules_csv: Path, blackbox: str = "none"):
        self.input_csv, self.rules_csv, self.blackbox = input_csv, rules_csv, blackbox
        self._lock = threading.Lock()
        self._stamp = None
        self.user_days, self.ruleset, self.cases = [], None, []
        self.error: str | None = None
        self.refresh()
        if self.ruleset is None:
            raise SystemExit(f"cannot start: {self.error}")

    def refresh(self) -> None:
        with self._lock:
            stamp = (self.input_csv.stat().st_mtime_ns, self.rules_csv.stat().st_mtime_ns)
            if stamp == self._stamp:
                return
            try:
                ruleset = load_cycle_rules(self.rules_csv)
                user_days = load_user_days(self.input_csv)
                detector = make_detector(self.blackbox, ruleset)
                cases = whitebox.evaluate_all(user_days, ruleset) + detector.detect(user_days)
            except Exception as exc:  # keep serving the previous valid data
                self.error = f"{type(exc).__name__}: {exc}"
                self._stamp = stamp
                return
            self.user_days, self.ruleset, self.cases = user_days, ruleset, cases
            self.error, self._stamp = None, stamp


def make_handler(state: State):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload) -> None:
            self._send(code, json.dumps(payload).encode(), "application/json")

        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            if url.path in ("/", "/index.html"):
                self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
                return
            if not url.path.startswith("/api/"):
                self._send(404, b"not found", "text/plain")
                return
            state.refresh()
            if url.path == "/api/status":
                self._json(200, {"error": state.error})
            elif url.path == "/api/dates":
                self._json(200, available_dates(state.user_days))
            elif url.path == "/api/day":
                raw = parse_qs(url.query).get("date", [""])[0]
                try:
                    day = date.fromisoformat(raw)
                except ValueError:
                    self._json(400, {"error": "date must be YYYY-MM-DD"})
                    return
                payload = build_day(day, state.user_days, state.cases, state.ruleset)
                payload["data_error"] = state.error
                self._json(200, payload)
            else:
                self._send(404, b"not found", "text/plain")

        def log_message(self, *args):  # quiet
            pass

    return Handler


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Serve the coin fraud dashboard.")
    p.add_argument("--input", type=Path, required=True, help="user-day CSV")
    p.add_argument("--rules", type=Path, default=Path("config/cycle_rules.csv"))
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--blackbox", choices=["none", "dummy"], default="none",
                   help="'dummy' = demo heuristics standing in for the real model")
    args = p.parse_args(argv)
    state = State(args.input, args.rules, args.blackbox)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(state))
    print(f"Dashboard: http://127.0.0.1:{args.port}/  (Ctrl+C to stop)")
    server.serve_forever()


if __name__ == "__main__":
    main()
