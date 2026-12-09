"""Seatalk group webhook sender.

Dry-run by default: nothing is sent unless `--send` is given on the command line.
Reads SEATALK_WEBHOOK_URL (and SEATALK_SIGNING_SECRET) from the environment or the
git-ignored `.env` file. Secrets are never printed.

    python -m cfd.seatalk --test            # dry run: shows the test message only
    python -m cfd.seatalk --test --send     # sends ONE test message to the group

NOTE: the request body is the plain text format ({"tag": "text", "text": {"content": ...}}).
How the signing secret must be used is NOT verified (the SeaTalk docs need a login), so
the secret is loaded but not applied yet. If the webhook rejects unsigned requests, the
response says so and nothing is posted.
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env(path: Path = ENV_FILE) -> dict[str, str]:
    """Environment variables take priority over the .env file."""
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    for k in ("SEATALK_WEBHOOK_URL", "SEATALK_SIGNING_SECRET", "SEATALK_DATA_LABEL",
              "OPENAI_API_KEY", "BLACKBOX_MODEL", "LLM_MAX_CALLS", "ASSISTANT_MODEL", "ASSISTANT_MAX_CALLS"):
        if os.environ.get(k):
            values[k] = os.environ[k]
    return values


def send_text(webhook_url: str, content: str, timeout: float = 10.0) -> dict:
    """POST one plain text message. Returns the parsed JSON response; raises on HTTP errors."""
    if not webhook_url.startswith("https://openapi.seatalk.io/"):
        raise ValueError("refusing to post to a URL that is not https://openapi.seatalk.io/")
    body = json.dumps({"tag": "text", "text": {"content": content}}).encode("utf-8")
    req = urllib.request.Request(webhook_url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Seatalk returned HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}") from exc
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {"raw": raw[:300]}
    data["http_status"] = status
    return data


TEST_MESSAGE = (
    "[TEST] Coin Fraud Alert (TAXI in CFD)\n"
    "This is a connection test from the hackathon project. It uses dummy data only. "
    "No real fraud has been detected."
)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Seatalk group alert sender (dry-run unless --send).")
    p.add_argument("--test", action="store_true", help="use the built-in test message")
    p.add_argument("--message", help="custom message text")
    p.add_argument("--send", action="store_true", help="actually send (otherwise dry run)")
    args = p.parse_args(argv)
    message = args.message or (TEST_MESSAGE if args.test else None)
    if not message:
        p.error("give --test or --message")
    env = load_env()
    url = env.get("SEATALK_WEBHOOK_URL")
    if not url:
        raise SystemExit("SEATALK_WEBHOOK_URL is not set (see .env.example)")
    if not args.send:
        print("DRY RUN, nothing sent. Message would be:\n" + message)
        return
    print("Seatalk response:", send_text(url, message))


if __name__ == "__main__":
    main()
