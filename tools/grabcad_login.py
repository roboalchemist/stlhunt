#!/usr/bin/env python3
"""Log into GrabCAD with Camoufox and save a Playwright storage_state.

GrabCAD's community login form is rendered by Angular; this helper opens the
login page in Camoufox, fills ``member[email]`` / ``member[password]``, waits
for the dashboard, and saves the browser state. Import it into stlhunt with:

    python tools/grabcad_login.py --op-item <uuid> --vault <vault>
    stlhunt auth import-state grabcad ~/.config/stlhunt/grabcad_state.json

Credentials can come from --email/--password, environment variables
STLHUNT_GRABCAD_EMAIL / STLHUNT_GRABCAD_PASSWORD, or a 1Password item. Secrets
are never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

try:
    from camoufox.sync_api import Camoufox
except ImportError:  # pragma: no cover - optional browser tool
    print(
        "camoufox is required: pip install camoufox (or use the camoufox-cli venv)",
        file=sys.stderr,
    )
    raise SystemExit(1) from None

LOGIN_URL = "https://grabcad.com/community/login"
DASHBOARD_URL = "https://grabcad.com/dashboard"


def _credentials(args: argparse.Namespace) -> tuple[str, str]:
    email = args.email or os.environ.get("STLHUNT_GRABCAD_EMAIL")
    password = args.password or os.environ.get("STLHUNT_GRABCAD_PASSWORD")
    if args.op_item and (not email or not password):
        proc = subprocess.run(
            [
                "op",
                "item",
                "get",
                args.op_item,
                "--vault",
                args.vault,
                "--format",
                "json",
                "--reveal",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        item = json.loads(proc.stdout)
        fields = item.get("fields", [])
        email = email or next((f.get("value") for f in fields if f.get("id") == "username"), None)
        password = password or next(
            (f.get("value") for f in fields if f.get("id") == "password"), None
        )
    if not email or not password:
        raise SystemExit(
            "Provide --email/--password, set STLHUNT_GRABCAD_EMAIL/PASSWORD, "
            "or pass --op-item <uuid> --vault <vault>"
        )
    return email, password


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(Path.home() / ".config" / "stlhunt" / "grabcad_state.json"),
        help="Output storage_state JSON path",
    )
    parser.add_argument("--email", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument(
        "--op-item",
        default=None,
        help="1Password item UUID/name holding GrabCAD login",
    )
    parser.add_argument("--vault", default=os.environ.get("STLHUNT_OP_VAULT", "Private"))
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run headless (default is headed so any challenge can be solved)",
    )
    args = parser.parse_args()
    email, password = _credentials(args)
    out_path = Path(args.out).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with Camoufox(headless=args.headless, humanize=True) as browser:
        ctx = browser.new_context() if hasattr(browser, "new_context") else browser
        page = ctx.new_page()
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector('input[name="member[email]"]', timeout=30000)
        page.fill('input[name="member[email]"]', email)
        page.fill('input[name="member[password]"]', password)
        page.locator("button", has_text="Sign In").first.click()
        try:
            page.wait_for_url(lambda u: "dashboard" in u or "login" not in u, timeout=30000)
        except Exception:
            pass
        page.wait_for_timeout(3000)
        if "dashboard" not in page.url and "login" in page.url:
            print(
                f"GrabCAD login did not complete (still at {page.url}).",
                file=sys.stderr,
            )
            return 1
        ctx.storage_state(path=str(out_path))
        print(f"Saved GrabCAD session state to {out_path}")
        print(f"Now run: stlhunt auth import-state grabcad {out_path}")
        _ = DASHBOARD_URL  # documented reference URL
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
