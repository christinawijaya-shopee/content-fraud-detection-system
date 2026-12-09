"""Local web server: serves the dashboard and a small JSON API.

    python -m cfd.server --input data/dummy_user_days.csv --port 8000

Data and rules are re-read when the files change, so dropping in a new CSV or
editing config/cycle_rules.csv takes effect on the next refresh. If a reload
fails (bad CSV or invalid rules) the last valid data keeps being served and the
error is reported by /api/status. Binds to localhost only.
"""
from __future__ import annotations

import argparse
import base64
import hmac
import json
import os
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import seatalk, whitebox
from .assistant import Assistant, AssistantError, RateLimited
from .alert import build_message, label_from_env
from .api import available_dates, build_day, build_range
from .report import DEFAULT_COIN_SCALE
from .blackbox import BLACKBOX_CHOICES, make_detector
from .llm_blackbox import BlackboxError
from .config import load_cycle_rules
from .loaders import FORMATS, load_input, source_paths

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class State:
    """Holds the latest valid data; reloads when source files change."""

    def __init__(self, input_path: Path, rules_csv: Path, blackbox: str = "none", fmt: str = "csv",
                 sample_pct: float = 100, coin_scale: int = 1):
        self.input_path, self.rules_csv, self.blackbox, self.fmt = input_path, rules_csv, blackbox, fmt
        self.sample_pct = sample_pct
        self.coin_scale = coin_scale
        self._lock = threading.Lock()
        self._stamp = None
        self.user_days, self.ruleset, self.cases = [], None, []
        self.error: str | None = None
        self.detector = None
        self.blackbox_error: str | None = None  # setup problem (e.g. missing key); rules still work
        self._memo: dict = {}  # date -> blackbox cases, only for lazy (per-date) detectors
        self._day_locks: dict = {}
        self.refresh()
        if self.ruleset is None:
            raise SystemExit(f"cannot start: {self.error}")

    def refresh(self) -> None:
        with self._lock:
            try:
                stamp = tuple(p.stat().st_mtime_ns for p in [*source_paths(self.input_path, self.fmt), self.rules_csv])
            except OSError as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                return
            if stamp == self._stamp:
                return
            try:
                ruleset = load_cycle_rules(self.rules_csv)
                user_days = load_input(self.input_path, self.fmt, ruleset, self.sample_pct)
                cases = whitebox.evaluate_all(user_days, ruleset)
                detector, bb_error = None, None
                try:
                    detector = make_detector(self.blackbox, ruleset)
                except BlackboxError as exc:
                    bb_error = str(exc)
                if detector is not None and not hasattr(detector, "detect_day"):
                    cases += detector.detect(user_days)  # cheap detectors run once, for all dates
            except Exception as exc:  # keep serving the previous valid data
                self.error = f"{type(exc).__name__}: {exc}"
                self._stamp = stamp
                return
            self.user_days, self.ruleset, self.cases = user_days, ruleset, cases
            self.detector, self.blackbox_error, self._memo = detector, bb_error, {}
            self.error, self._stamp = None, stamp

    def cases_for_day(self, day: date):
        """(cases for that date, blackbox error or None). The LLM blackbox runs lazily, once per date."""
        base = [c for c in self.cases if c.grass_date == day]
        det = self.detector
        if det is None or not hasattr(det, "detect_day"):
            return base, self.blackbox_error
        with self._day_locks.setdefault(day, threading.Lock()):
            if day not in self._memo:
                try:
                    self._memo[day] = det.detect_day(day, self.user_days)
                except BlackboxError as exc:
                    return base, str(exc)  # not remembered: the next view tries again
            return base + self._memo[day], None


MAX_LLM_RANGE_DAYS = 7  # the AI blackbox runs once per date, so a long range would call the API many times


def range_payload(state: State, start: date, end: date) -> dict:
    """Cumulative dashboard payload for start..end. Raises ValueError for a bad range (start after end, no data).

    The AI blackbox runs once per date and costs API calls, so a range longer than MAX_LLM_RANGE_DAYS
    is answered with the rule-based results only, and `blackbox_error` says so (the dashboard shows it)."""
    lazy = state.detector is not None and hasattr(state.detector, "detect_day")
    days = {ud.grass_date for ud in state.user_days if start <= ud.grass_date <= end}
    skip_blackbox = lazy and len(days) > MAX_LLM_RANGE_DAYS
    errors: list[str] = []
    if skip_blackbox:
        errors.append(f"Ranges over {MAX_LLM_RANGE_DAYS} days skip the AI blackbox, because it runs once per day "
                      f"and costs API calls (you picked {len(days)} days). Pick {MAX_LLM_RANGE_DAYS} days or fewer "
                      f"to include it.")

    def cases(day: date):
        if skip_blackbox:
            return [c for c in state.cases if c.grass_date == day]
        found, err = state.cases_for_day(day)
        if err:
            errors.append(err)
        return found

    payload = build_range(start, end, state.user_days, cases, state.ruleset, state.coin_scale)
    payload["data_error"] = state.error
    payload["blackbox_error"] = errors[0] if errors else None
    return payload


SEND_COOLDOWN_S = 60  # at most one Seatalk send per minute from the dashboard


def make_handler(state: State, send_enabled: bool = False, sender=None, assistant: Assistant | None = None,
                 auto_send: bool = False, password: str | None = None):
    sender = sender or seatalk.send_text
    send_lock = threading.Lock()
    last_sent = [None]  # monotonic time of the last successful send
    auto_sent: set = set()  # dates already auto-sent in this server run (never sent twice)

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

        def _auth_ok(self) -> bool:
            """HTTP Basic auth when a password is set (any user name). Constant-time comparison."""
            if not password:
                return True
            try:
                given = base64.b64decode((self.headers.get("Authorization") or "")[6:]).decode("utf-8").split(":", 1)[1]
            except Exception:
                given = ""
            if hmac.compare_digest(given.encode(), password.encode()):
                return True
            body = b"Password required"
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Coin Fraud Alert"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return False

        def do_GET(self):  # noqa: N802
            if not self._auth_ok():
                return
            url = urlparse(self.path)
            if url.path in ("/", "/index.html"):
                self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
                return
            if not url.path.startswith("/api/"):
                self._send(404, b"not found", "text/plain")
                return
            state.refresh()
            if url.path == "/api/status":
                self._json(200, {"error": state.error, "seatalk_send_enabled": send_enabled, "blackbox": state.blackbox,
                                 "assistant_enabled": assistant is not None,
                                 "auto_seatalk": bool(send_enabled and auto_send)})
            elif url.path == "/api/dates":
                self._json(200, available_dates(state.user_days))
            elif url.path == "/api/day":
                raw = parse_qs(url.query).get("date", [""])[0]
                try:
                    day = date.fromisoformat(raw)
                except ValueError:
                    self._json(400, {"error": "date must be YYYY-MM-DD"})
                    return
                day_cases, bb_error = state.cases_for_day(day)
                payload = build_day(day, state.user_days, day_cases, state.ruleset, state.coin_scale)
                payload["data_error"] = state.error
                payload["blackbox_error"] = bb_error
                self._json(200, payload)
            elif url.path == "/api/range":
                q = parse_qs(url.query)
                try:
                    start = date.fromisoformat(q.get("start", [""])[0])
                    end = date.fromisoformat(q.get("end", [""])[0])
                except ValueError:
                    self._json(400, {"error": "start and end must be YYYY-MM-DD"})
                    return
                try:
                    payload = range_payload(state, start, end)
                except ValueError as exc:  # start after end, no data in range, or too long with the AI blackbox
                    self._json(400, {"error": str(exc)})
                    return
                self._json(200, payload)
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):  # noqa: N802
            if not self._auth_ok():
                return
            url = urlparse(self.path)
            if url.path == "/api/ask":
                self._ask()
                return
            if url.path != "/api/seatalk/send":
                self._send(404, b"not found", "text/plain")
                return
            if not send_enabled:
                self._json(403, {"error": "Seatalk sending is disabled. Start the server with --allow-seatalk-send."})
                return
            if self.headers.get("X-CFD-Confirm") != "1":  # blocks cross-site form posts
                self._json(400, {"error": "missing confirmation header"})
                return
            try:
                day = date.fromisoformat(parse_qs(url.query).get("date", [""])[0])
            except ValueError:
                self._json(400, {"error": "date must be YYYY-MM-DD"})
                return
            env = seatalk.load_env()
            webhook = env.get("SEATALK_WEBHOOK_URL")
            if not webhook:
                self._json(500, {"error": "SEATALK_WEBHOOK_URL is not set (see .env.example)"})
                return
            auto = self.headers.get("X-CFD-Auto") == "1"
            if auto and not auto_send:
                self._json(403, {"error": "Auto-send is off. Start the server with --auto-seatalk."})
                return
            with send_lock:
                if auto and day in auto_sent:
                    self._json(200, {"sent": False, "reason": f"{day} was already sent automatically"})
                    return
                if last_sent[0] is not None and time.monotonic() - last_sent[0] < SEND_COOLDOWN_S:
                    wait = int(SEND_COOLDOWN_S - (time.monotonic() - last_sent[0])) + 1
                    self._json(429, {"error": f"Already sent a moment ago. Try again in {wait} s."})
                    return
                state.refresh()
                message = build_message(day, state.cases_for_day(day)[0], label_from_env(env), state.coin_scale)
                try:
                    resp = sender(webhook, message)
                except Exception as exc:  # report the failure; the message was not confirmed sent
                    self._json(502, {"error": f"Seatalk send failed: {exc}"})
                    return
                last_sent[0] = time.monotonic()
                if auto:
                    auto_sent.add(day)
            self._json(200, {"sent": True, "message_id": resp.get("message_id")})

        def _ask(self) -> None:
            if assistant is None:
                self._json(503, {"error": "The helper is off. Set OPENAI_API_KEY in .env and restart the server."})
                return
            if self.headers.get("X-CFD-Confirm") != "1":
                self._json(400, {"error": "missing confirmation header"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 < length <= 8192:
                    raise ValueError("bad length")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                day = date.fromisoformat(str(body.get("date", "")))
                section = str(body.get("section") or "")
            except (ValueError, UnicodeDecodeError, AttributeError):
                self._json(400, {"error": "send JSON with date (YYYY-MM-DD), question and optional section"})
                return
            state.refresh()
            try:
                if body.get("start"):  # a cumulative range was picked on the dashboard
                    payload = range_payload(state, date.fromisoformat(str(body["start"])), day)
                else:
                    day_cases, _ = state.cases_for_day(day)
                    payload = build_day(day, state.user_days, day_cases, state.ruleset, state.coin_scale)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            try:
                answer = assistant.ask(str(body.get("question", "")), section, body.get("name", ""),
                                       body.get("user", ""), payload, state.ruleset, body.get("history"),
                                       row_date=str(body.get("row_date") or ""))
            except RateLimited as exc:
                self._json(429, {"error": str(exc)})
            except AssistantError as exc:
                self._json(502, {"error": str(exc)})
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            else:
                self._json(200, {"answer": answer})

        def log_message(self, *args):  # quiet
            pass

    return Handler


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Serve the coin fraud dashboard.")
    p.add_argument("--input", type=Path, default=Path("data"), help="default: the data/ folder with every dataset (--format all)")
    p.add_argument("--format", choices=FORMATS, default="all", help="input format (see cfd/loaders.py); default all = every dataset in data/")
    p.add_argument("--sample-pct", type=float, default=1, help="viewing/all formats: keep this %% of the blackbox team's 1M-row users (default 1, about the size of the whitebox team's days)")
    p.add_argument("--coin-scale", type=int, default=DEFAULT_COIN_SCALE, help="DEMO ONLY: multiply displayed coin amounts so the dummy impact looks realistic (default %d; 1 = as measured)" % DEFAULT_COIN_SCALE)
    p.add_argument("--rules", type=Path, default=Path("config/cycle_rules.csv"))
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8000))
    p.add_argument("--host", default="127.0.0.1",
                   help="bind address; use 0.0.0.0 to serve other machines (then CFD_ACCESS_PASSWORD is required)")
    p.add_argument("--blackbox", choices=(*BLACKBOX_CHOICES, "auto"), default="auto",
                   help="default auto = the AI blackbox (llm) when OPENAI_API_KEY is set, otherwise none; "
                        "'dummy' = hand-written demo heuristics; 'llm' = OpenAI model, runs once per date "
                        "on first view (calls the API, needs OPENAI_API_KEY)")
    p.add_argument("--demo", action="store_true",
                   help="everything on for the live demo: --allow-seatalk-send and --auto-seatalk "
                        "(the day's summary is posted to the Seatalk group when a replay finishes)")
    p.add_argument("--allow-seatalk-send", action="store_true",
                   help="enable the dashboard's Send to Seatalk button (off by default; max 1 send/minute)")
    p.add_argument("--auto-seatalk", action="store_true",
                   help="also send the day's summary to Seatalk automatically when a replay finishes "
                        "(needs --allow-seatalk-send; once per date per server run, max 1 send/minute)")
    p.add_argument("--no-assistant", action="store_true",
                   help="turn off the dashboard's AI helper chat (it is on when OPENAI_API_KEY is set)")
    args = p.parse_args(argv)
    password = os.environ.get("CFD_ACCESS_PASSWORD") or None
    if args.host not in ("127.0.0.1", "localhost", "::1") and not password:
        p.error("serving beyond this machine needs a password: set the CFD_ACCESS_PASSWORD environment variable")
    if args.demo:
        args.allow_seatalk_send = args.auto_seatalk = True
    if args.blackbox == "auto":
        args.blackbox = "llm" if seatalk.load_env().get("OPENAI_API_KEY") else "none"
        print(f"Blackbox: {args.blackbox}" + ("" if args.blackbox == "llm" else " (set OPENAI_API_KEY in .env for the AI blackbox)"))
    if args.auto_seatalk and not args.allow_seatalk_send:
        p.error("--auto-seatalk needs --allow-seatalk-send")
    state = State(args.input, args.rules, args.blackbox, args.format, args.sample_pct, args.coin_scale)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(state, args.allow_seatalk_send,
                                                                  assistant=None if args.no_assistant else Assistant.from_env(),
                                                                  auto_send=args.auto_seatalk, password=password))
    print(f"Seatalk: send button {'on' if args.allow_seatalk_send else 'off'}, auto-send {'on' if args.auto_seatalk else 'off'}")
    print(f"Dashboard: http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.port}/  (Ctrl+C to stop)"
          + ("  [password protected]" if password else ""))
    server.serve_forever()


if __name__ == "__main__":
    main()
